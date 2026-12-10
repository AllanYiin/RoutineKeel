//! Local configuration changes are checked, backed up, and journaled before the first write.

use std::{
    collections::HashSet,
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    path::{Component, Path, PathBuf},
};

use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tempfile::NamedTempFile;
use uuid::Uuid;

const LIMIT: u64 = 16 * 1024 * 1024;
const JOURNAL: &str = "transaction.json";

pub type Fingerprint = [u8; 32];

#[derive(Eq, PartialEq)]
pub struct FileChange {
    pub path: PathBuf,
    pub expected: Option<Fingerprint>,
    pub create_directories: Vec<PathBuf>,
    pub replacement: Option<Vec<u8>>,
}

#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum TransactionState {
    Applying,
    Applied,
    Restored,
    NeedsRecovery,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TransactionReceipt {
    pub transaction_id: Uuid,
    pub state: TransactionState,
    pub changed: Vec<PathBuf>,
    pub outstanding: Vec<PathBuf>,
    #[serde(default)]
    pub retained_directories: Vec<PathBuf>,
    pub error: Option<String>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum RestoreAction {
    RestoreFile,
    RemoveCreatedFile,
    RemoveEmptyCreatedDirectory,
    PreserveDirectory,
    Unchanged,
    Conflict,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RestoreTarget {
    pub path: PathBuf,
    pub action: RestoreAction,
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RestorePlan {
    pub plan_id: Uuid,
    pub transaction_id: Uuid,
    pub targets: Vec<RestoreTarget>,
    #[serde(skip)]
    observed: Vec<Option<Option<Fingerprint>>>,
    #[serde(skip)]
    state: TransactionState,
}

#[derive(Deserialize, Serialize)]
struct Target {
    path: PathBuf,
    before: Option<Fingerprint>,
    after: Option<Fingerprint>,
}

#[derive(Clone, Copy, Deserialize, Eq, PartialEq, Serialize)]
struct DirectoryId {
    volume: u64,
    file: u64,
}

#[derive(Deserialize, Serialize)]
struct CreatedDirectory {
    path: PathBuf,
    identity: Option<DirectoryId>,
}

#[derive(Deserialize, Serialize)]
struct Journal {
    state: TransactionState,
    targets: Vec<Target>,
    outstanding: Vec<PathBuf>,
    #[serde(default)]
    created_directories: Vec<CreatedDirectory>,
    #[serde(default)]
    retained_directories: Vec<PathBuf>,
}

pub struct TransactionStore {
    root: PathBuf,
}

impl TransactionStore {
    pub fn new(root: PathBuf) -> Self {
        Self { root }
    }

    pub fn apply(&self, changes: &[FileChange]) -> io::Result<TransactionReceipt> {
        self.apply_using(changes, |_, _| Ok(()))
    }

    fn apply_using(
        &self,
        changes: &[FileChange],
        before_write: impl Fn(usize, &Path) -> io::Result<()>,
    ) -> io::Result<TransactionReceipt> {
        let _lock = self.lock()?;
        if self.has_pending()? {
            return Err(io::Error::other("recover the previous transaction first"));
        }

        let mut unique = HashSet::new();
        let mut seen_directories = HashSet::new();
        let mut created_directories = Vec::new();
        let mut backups = Vec::with_capacity(changes.len());
        let mut targets = Vec::with_capacity(changes.len());
        for change in changes {
            let missing = directories_to_create(&change.path)?;
            if missing != change.create_directories {
                return Err(io::Error::other("settings directory changed after preview"));
            }
            for path in missing {
                if seen_directories.insert(path_identity(&path)) {
                    created_directories.push(CreatedDirectory {
                        path,
                        identity: None,
                    });
                }
            }
            let identity = path_identity(&change.path);
            if !unique.insert(identity)
                || change
                    .replacement
                    .as_ref()
                    .is_some_and(|bytes| bytes.len() as u64 > LIMIT)
            {
                return Err(io::Error::other("invalid or repeated transaction target"));
            }
            let before = read_file(&change.path)?;
            if before.as_deref().map(fingerprint) != change.expected {
                return Err(io::Error::other("stale preview"));
            }
            let after = change.replacement.as_deref().map(fingerprint);
            if after == change.expected {
                return Err(io::Error::other("transaction includes an unchanged file"));
            }
            targets.push(Target {
                path: change.path.clone(),
                before: change.expected,
                after,
            });
            backups.push(before);
        }
        if targets.is_empty() {
            return Err(io::Error::other("nothing to apply"));
        }

        let id = Uuid::new_v4();
        let directory = self.root.join(id.to_string());
        create_private_directory(&directory)?;
        for (index, before) in backups.into_iter().enumerate() {
            if let Some(bytes) = before {
                let location = directory.join(backup_name(index));
                write_new_private(&location, &bytes)?;
            }
        }

        let mut journal = Journal {
            state: TransactionState::Applying,
            targets,
            outstanding: vec![],
            created_directories,
            retained_directories: vec![],
        };
        save_journal(&directory, &journal)?;
        let result = (|| {
            for index in 0..journal.created_directories.len() {
                let entry = &mut journal.created_directories[index];
                validate_directories(
                    entry
                        .path
                        .parent()
                        .ok_or_else(|| io::Error::other("missing parent"))?,
                )?;
                create_private_directory(&entry.path)?;
                entry.identity = Some(directory_id(&entry.path)?);
                save_journal(&directory, &journal)?;
            }
            for (index, change) in changes.iter().enumerate() {
                before_write(index, &change.path)?;
                if journal
                    .created_directories
                    .iter()
                    .any(|entry| change.path.starts_with(&entry.path) && !owns_directory(entry))
                {
                    return Err(io::Error::other("settings directory changed during apply"));
                }
                match &change.replacement {
                    Some(bytes) => replace_checked(&change.path, change.expected, bytes)?,
                    None => remove_checked(&change.path, change.expected)?,
                }
                if read_file(&change.path)?.as_deref().map(fingerprint)
                    != journal.targets[index].after
                {
                    return Err(io::Error::other("target verification failed"));
                }
            }
            journal.state = TransactionState::Applied;
            save_journal(&directory, &journal)
        })();
        if let Err(error) = result {
            restore(&directory, &mut journal);
            save_journal(&directory, &journal)?;
            return Ok(to_receipt(id, journal, Some(error.to_string())));
        }
        Ok(to_receipt(id, journal, None))
    }

    /// Recovers an interrupted transaction. Applied transactions require a separate rollback action.
    pub fn recover(&self, id: Uuid) -> io::Result<TransactionReceipt> {
        let _lock = self.lock()?;
        let directory = self.root.join(id.to_string());
        let mut journal = self.read_journal(&directory)?;
        if matches!(
            journal.state,
            TransactionState::Applying | TransactionState::NeedsRecovery
        ) {
            restore(&directory, &mut journal);
            save_journal(&directory, &journal)?;
        }
        Ok(to_receipt(id, journal, None))
    }

    pub fn pending(&self) -> io::Result<Vec<Uuid>> {
        if !self.root.exists() {
            return Ok(vec![]);
        }
        let _lock = self.lock()?;
        self.pending_under_lock()
    }

    pub fn recent(&self) -> io::Result<Vec<TransactionReceipt>> {
        if !self.root.exists() {
            return Ok(vec![]);
        }
        validate_directories(&self.root)?;
        let mut receipts = Vec::new();
        for entry in fs::read_dir(&self.root)? {
            let entry = entry?;
            let Ok(id) = entry.file_name().to_string_lossy().parse::<Uuid>() else {
                continue;
            };
            let file = entry.path().join(JOURNAL);
            if file.is_file() {
                let updated = fs::metadata(&file)?.modified()?;
                let journal = self.read_journal(&entry.path())?;
                receipts.push((updated, to_receipt(id, journal, None)));
            }
        }
        receipts.sort_by_key(|(updated, _)| std::cmp::Reverse(*updated));
        Ok(receipts
            .into_iter()
            .take(32)
            .map(|(_, receipt)| receipt)
            .collect())
    }

    pub fn plan_restore(&self, id: Uuid, allowed: &[PathBuf]) -> io::Result<RestorePlan> {
        let directory = self.root.join(id.to_string());
        let journal = self.read_journal(&directory)?;
        restore_plan(id, &journal, allowed)
    }

    pub fn apply_restore(
        &self,
        plan: &RestorePlan,
        allowed: &[PathBuf],
    ) -> io::Result<TransactionReceipt> {
        let _lock = self.lock()?;
        let directory = self.root.join(plan.transaction_id.to_string());
        let mut journal = self.read_journal(&directory)?;
        let current = restore_plan(plan.transaction_id, &journal, allowed)?;
        if plan.observed != current.observed
            || plan.state != current.state
            || plan.targets != current.targets
        {
            return Err(io::Error::other("restore preview is stale"));
        }
        journal.state = TransactionState::NeedsRecovery;
        save_journal(&directory, &journal)?;
        restore(&directory, &mut journal);
        save_journal(&directory, &journal)?;
        Ok(to_receipt(plan.transaction_id, journal, None))
    }

    fn has_pending(&self) -> io::Result<bool> {
        Ok(!self.pending_under_lock()?.is_empty())
    }

    fn pending_under_lock(&self) -> io::Result<Vec<Uuid>> {
        let mut result = Vec::new();
        for entry in fs::read_dir(&self.root)? {
            let entry = entry?;
            let Ok(id) = entry.file_name().to_string_lossy().parse::<Uuid>() else {
                continue;
            };
            let directory = self.root.join(id.to_string());
            let path = directory.join(JOURNAL);
            if !path.try_exists()? {
                continue;
            }
            let journal = self.read_journal(&directory)?;
            if matches!(
                journal.state,
                TransactionState::Applying | TransactionState::NeedsRecovery
            ) {
                result.push(id);
            }
        }
        Ok(result)
    }

    fn read_journal(&self, directory: &Path) -> io::Result<Journal> {
        validate_directories(directory)?;
        let bytes = read_file(&directory.join(JOURNAL))?
            .ok_or_else(|| io::Error::other("transaction not found"))?;
        serde_json::from_slice(&bytes).map_err(io::Error::other)
    }

    fn lock(&self) -> io::Result<File> {
        if !self.root.exists() {
            let parent = self
                .root
                .parent()
                .ok_or_else(|| io::Error::other("invalid transaction directory"))?;
            validate_directories(parent)?;
            match create_private_directory(&self.root) {
                Ok(()) => {}
                Err(error) if error.kind() == io::ErrorKind::AlreadyExists => {}
                Err(error) => return Err(error),
            }
        }
        validate_directories(&self.root)?;
        let lock_path = self.root.join("setup.lock");
        validate_target(&lock_path)?;
        let lock = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(false)
            .open(lock_path)?;
        lock.try_lock()
            .map_err(|_| io::Error::other("another setup transaction is active"))?;
        Ok(lock)
    }
}

fn restore_plan(id: Uuid, journal: &Journal, allowed: &[PathBuf]) -> io::Result<RestorePlan> {
    let allowed_keys: HashSet<_> = allowed.iter().map(|path| path_identity(path)).collect();
    let mut targets = Vec::with_capacity(journal.targets.len());
    let mut observed = Vec::with_capacity(journal.targets.len());
    for target in &journal.targets {
        if !allowed_keys.contains(&path_identity(&target.path)) {
            return Err(io::Error::other(
                "restore target is outside the detected settings locations",
            ));
        }
        let live = if unowned_created_parent(journal, &target.path) {
            None
        } else {
            directories_to_create(&target.path)
                .and_then(|_| read_file(&target.path))
                .map(|bytes| bytes.as_deref().map(fingerprint))
                .ok()
        };
        let action = match live {
            Some(state) if state == target.before => RestoreAction::Unchanged,
            Some(state) if state == target.after && target.before.is_some() => {
                RestoreAction::RestoreFile
            }
            Some(state) if state == target.after => RestoreAction::RemoveCreatedFile,
            _ => RestoreAction::Conflict,
        };
        observed.push(live);
        targets.push(RestoreTarget {
            path: target.path.clone(),
            action,
        });
    }
    for entry in journal.created_directories.iter().rev() {
        if !is_recorded_parent(journal, &entry.path) {
            return Err(io::Error::other(
                "restore directory is outside the recorded settings locations",
            ));
        }
        let action = match fs::symlink_metadata(&entry.path) {
            Err(error) if error.kind() == io::ErrorKind::NotFound => RestoreAction::Unchanged,
            _ if owns_directory(entry) => RestoreAction::RemoveEmptyCreatedDirectory,
            _ => RestoreAction::PreserveDirectory,
        };
        targets.push(RestoreTarget {
            path: entry.path.clone(),
            action,
        });
    }
    Ok(RestorePlan {
        plan_id: Uuid::new_v4(),
        transaction_id: id,
        targets,
        observed,
        state: journal.state,
    })
}

pub fn fingerprint(bytes: &[u8]) -> Fingerprint {
    let mut result = [0; 32];
    result.copy_from_slice(&Sha256::digest(bytes));
    result
}

fn restore(directory: &Path, journal: &mut Journal) {
    journal.outstanding = journal
        .targets
        .iter()
        .enumerate()
        .rev()
        .filter_map(|(index, target)| {
            if !unowned_created_parent(journal, &target.path)
                && restore_target(directory, index, target).is_ok()
            {
                None
            } else {
                Some(target.path.clone())
            }
        })
        .collect();
    journal.retained_directories.clear();
    for entry in journal.created_directories.iter().rev() {
        if !is_recorded_parent(journal, &entry.path) {
            journal.outstanding.push(entry.path.clone());
            continue;
        }
        if matches!(fs::symlink_metadata(&entry.path), Err(error) if error.kind() == io::ErrorKind::NotFound)
        {
            continue;
        }
        if !owns_directory(entry) {
            journal.retained_directories.push(entry.path.clone());
            continue;
        }
        match fs::remove_dir(&entry.path) {
            Ok(()) => {
                if sync_parent(&entry.path).is_err() {
                    journal.outstanding.push(entry.path.clone());
                }
            }
            Err(error) if error.kind() == io::ErrorKind::DirectoryNotEmpty => {
                journal.retained_directories.push(entry.path.clone());
            }
            Err(_) => journal.outstanding.push(entry.path.clone()),
        }
    }
    journal.state = if journal.outstanding.is_empty() {
        TransactionState::Restored
    } else {
        TransactionState::NeedsRecovery
    };
}

fn restore_target(directory: &Path, index: usize, target: &Target) -> io::Result<()> {
    directories_to_create(&target.path)?;
    let current = read_file(&target.path)?.as_deref().map(fingerprint);
    if current == target.before {
        return Ok(());
    }
    if current != target.after {
        return Err(io::Error::other("target has external changes"));
    }
    match target.before {
        Some(expected) => {
            let bytes = read_file(&directory.join(backup_name(index)))?
                .filter(|bytes| fingerprint(bytes) == expected)
                .ok_or_else(|| io::Error::other("backup is missing or invalid"))?;
            replace_checked(&target.path, current, &bytes)
        }
        None => remove_checked(&target.path, current),
    }
}

fn remove_checked(path: &Path, expected: Option<Fingerprint>) -> io::Result<()> {
    validate_target(path)?;
    if expected.is_none() || read_file(path)?.as_deref().map(fingerprint) != expected {
        return Err(io::Error::other("target changed before removal"));
    }
    fs::remove_file(path)?;
    sync_parent(path)
}

fn backup_name(index: usize) -> String {
    format!("before-{index}.bin")
}

fn to_receipt(id: Uuid, journal: Journal, error: Option<String>) -> TransactionReceipt {
    let changed = if journal.state == TransactionState::Applied {
        journal
            .targets
            .into_iter()
            .map(|target| target.path)
            .collect()
    } else {
        vec![]
    };
    TransactionReceipt {
        transaction_id: id,
        state: journal.state,
        changed,
        outstanding: journal.outstanding,
        retained_directories: journal.retained_directories,
        error,
    }
}

fn save_journal(directory: &Path, journal: &Journal) -> io::Result<()> {
    let bytes = serde_json::to_vec_pretty(journal).map_err(io::Error::other)?;
    let target = directory.join(JOURNAL);
    let mut temp = NamedTempFile::new_in(directory)?;
    temp.write_all(&bytes)?;
    temp.as_file().sync_all()?;
    temp.persist(&target)?;
    sync_parent(&target)
}

fn read_file(path: &Path) -> io::Result<Option<Vec<u8>>> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.is_file() && !is_link(&metadata) => {
            let mut bytes = Vec::new();
            File::open(path)?.take(LIMIT + 1).read_to_end(&mut bytes)?;
            if bytes.len() as u64 > LIMIT {
                return Err(io::Error::other("configuration exceeds the size bound"));
            }
            Ok(Some(bytes))
        }
        Ok(_) => Err(io::Error::other("transaction target is not a regular file")),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(error) => Err(error),
    }
}

fn replace_checked(path: &Path, before: Option<Fingerprint>, bytes: &[u8]) -> io::Result<()> {
    validate_target(path)?;
    let parent = path
        .parent()
        .ok_or_else(|| io::Error::other("missing parent directory"))?;
    let mut temp = NamedTempFile::new_in(parent)?;
    temp.write_all(bytes)?;
    if before.is_some() {
        #[cfg(unix)]
        {
            use std::os::unix::fs::MetadataExt;
            let previous = fs::metadata(path)?;
            let candidate = temp.as_file().metadata()?;
            if previous.uid() != candidate.uid() || previous.gid() != candidate.gid() {
                return Err(io::Error::other(
                    "replacement cannot preserve file ownership",
                ));
            }
            temp.as_file().set_permissions(previous.permissions())?;
        }
    }
    temp.as_file().sync_all()?;
    validate_target(path)?;
    if read_file(path)?.as_deref().map(fingerprint) != before {
        return Err(io::Error::other("target changed after preflight"));
    }
    if before.is_some() {
        replace_existing(temp, path)?;
    } else {
        temp.persist_noclobber(path)?;
    }
    sync_parent(path)
}

#[cfg(not(windows))]
fn replace_existing(temp: NamedTempFile, target: &Path) -> io::Result<()> {
    temp.persist(target)?;
    Ok(())
}

#[cfg(windows)]
fn replace_existing(temp: NamedTempFile, target: &Path) -> io::Result<()> {
    use std::{os::windows::ffi::OsStrExt, ptr};
    use windows_sys::Win32::Storage::FileSystem::ReplaceFileW;

    // This operation retains the ACL of the existing file. Both inputs are owned,
    // NUL-terminated paths and the temporary file is closed before replacement.
    fn wide(path: &Path) -> Vec<u16> {
        path.as_os_str()
            .encode_wide()
            .chain(std::iter::once(0))
            .collect()
    }
    let temp_path = temp.into_temp_path();
    let from = wide(temp_path.as_ref());
    let to = wide(target);
    let result = unsafe {
        ReplaceFileW(
            to.as_ptr(),
            from.as_ptr(),
            ptr::null(),
            0,
            ptr::null(),
            ptr::null(),
        )
    };
    if result == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

fn validate_target(path: &Path) -> io::Result<()> {
    let parent = path
        .parent()
        .ok_or_else(|| io::Error::other("target has no parent"))?;
    validate_directories(parent)?;
    validate_target_entry(path)
}

/// Returns the exact parent directories that a preview must authorize, in creation order.
pub fn directories_to_create(path: &Path) -> io::Result<Vec<PathBuf>> {
    let parent = path
        .parent()
        .ok_or_else(|| io::Error::other("target has no parent"))?;
    if !path.is_absolute()
        || path.file_name().is_none()
        || path.components().any(|part| part == Component::ParentDir)
    {
        return Err(io::Error::other("absolute file path required"));
    }
    let mut missing = Vec::new();
    for directory in parent.ancestors() {
        match fs::symlink_metadata(directory) {
            Ok(metadata) if metadata.is_dir() && !is_link(&metadata) => {
                validate_directories(directory)?;
                break;
            }
            Ok(_) => {
                return Err(io::Error::other(
                    "transaction path contains a redirected directory",
                ));
            }
            Err(error)
                if error.kind() == io::ErrorKind::NotFound && directory.parent().is_some() =>
            {
                missing.push(directory.to_path_buf());
            }
            Err(error) => return Err(error),
        }
    }
    validate_target_entry(path)?;
    missing.reverse();
    Ok(missing)
}

fn validate_target_entry(path: &Path) -> io::Result<()> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.is_file() && !is_link(&metadata) => Ok(()),
        Ok(_) => Err(io::Error::other("target is not a regular file")),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(()),
        Err(error) => Err(error),
    }
}

fn owns_directory(entry: &CreatedDirectory) -> bool {
    validate_directories(&entry.path).is_ok()
        && entry
            .identity
            .is_some_and(|known| directory_id(&entry.path).is_ok_and(|current| current == known))
}

fn is_recorded_parent(journal: &Journal, path: &Path) -> bool {
    journal
        .targets
        .iter()
        .any(|target| target.path.starts_with(path) && target.path != path)
}

fn unowned_created_parent(journal: &Journal, path: &Path) -> bool {
    journal.created_directories.iter().any(|entry| {
        path.starts_with(&entry.path)
            && fs::symlink_metadata(&entry.path).is_ok()
            && !owns_directory(entry)
    })
}

#[cfg(unix)]
fn directory_id(path: &Path) -> io::Result<DirectoryId> {
    use std::os::unix::fs::MetadataExt;
    let metadata = fs::symlink_metadata(path)?;
    Ok(DirectoryId {
        volume: metadata.dev(),
        file: metadata.ino(),
    })
}

#[cfg(windows)]
fn directory_id(path: &Path) -> io::Result<DirectoryId> {
    use std::{
        mem::MaybeUninit,
        os::windows::{fs::OpenOptionsExt, io::AsRawHandle},
    };
    use windows_sys::Win32::Storage::FileSystem::{
        FILE_FLAG_BACKUP_SEMANTICS, FILE_FLAG_OPEN_REPARSE_POINT, GetFileInformationByHandle,
    };
    let directory = OpenOptions::new()
        .read(true)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT)
        .open(path)?;
    let mut info = MaybeUninit::uninit();
    // The directory handle stays open while Windows initializes the output record.
    if unsafe { GetFileInformationByHandle(directory.as_raw_handle(), info.as_mut_ptr()) } == 0 {
        return Err(io::Error::last_os_error());
    }
    let info = unsafe { info.assume_init() };
    Ok(DirectoryId {
        volume: u64::from(info.dwVolumeSerialNumber),
        file: (u64::from(info.nFileIndexHigh) << 32) | u64::from(info.nFileIndexLow),
    })
}

fn validate_directories(path: &Path) -> io::Result<()> {
    if !path.is_absolute() || path.components().any(|part| part == Component::ParentDir) {
        return Err(io::Error::other("absolute directory path required"));
    }
    for directory in path.ancestors() {
        let metadata = fs::symlink_metadata(directory)?;
        if !metadata.is_dir() || is_link(&metadata) {
            return Err(io::Error::other(
                "transaction path contains a redirected directory",
            ));
        }
    }
    Ok(())
}

fn is_link(metadata: &fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;
        metadata.file_type().is_symlink()
            || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0
    }
    #[cfg(not(windows))]
    metadata.file_type().is_symlink()
}

fn path_identity(path: &Path) -> PathBuf {
    #[cfg(windows)]
    {
        PathBuf::from(path.to_string_lossy().to_lowercase())
    }
    #[cfg(not(windows))]
    path.to_path_buf()
}

fn create_private_directory(path: &Path) -> io::Result<()> {
    let mut options = fs::DirBuilder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        options.mode(0o700);
    }
    options.recursive(false).create(path)
}

fn write_new_private(path: &Path, bytes: &[u8]) -> io::Result<()> {
    let mut options = OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(path)?;
    file.write_all(bytes)?;
    file.sync_all()
}

fn sync_parent(path: &Path) -> io::Result<()> {
    #[cfg(unix)]
    if let Some(parent) = path.parent() {
        File::open(parent)?.sync_all()?;
    }
    #[cfg(windows)]
    let _ = path;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use tempfile::TempDir;

    fn prepare(path: &Path, before: Option<&[u8]>, after: &[u8]) -> FileChange {
        FileChange {
            path: path.into(),
            expected: before.map(fingerprint),
            create_directories: directories_to_create(path).unwrap(),
            replacement: Some(after.to_vec()),
        }
    }

    #[test]
    fn apply_backs_up_and_verifies_two_files() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let first = root.join("codex.toml");
        let second = root.join("claude.json");
        fs::write(&first, b"previous").unwrap();
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store
            .apply(&[
                prepare(&first, Some(b"previous"), b"first"),
                prepare(&second, None, b"second"),
            ])
            .unwrap();
        assert_eq!(receipt.state, TransactionState::Applied);
        assert_eq!(fs::read(&first).unwrap(), b"first");
        assert_eq!(fs::read(&second).unwrap(), b"second");
        let backup = store
            .root
            .join(receipt.transaction_id.to_string())
            .join(backup_name(0));
        assert_eq!(fs::read(backup).unwrap(), b"previous");
        assert!(store.pending().unwrap().is_empty());
    }

    #[test]
    fn preflight_detects_stale_plan_before_writing_any_target() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let first = root.join("first");
        let second = root.join("second");
        fs::write(&first, b"old").unwrap();
        fs::write(&second, b"external").unwrap();
        let store = TransactionStore::new(root.join("transactions"));
        assert!(
            store
                .apply(&[
                    prepare(&first, Some(b"old"), b"first"),
                    prepare(&second, Some(b"old"), b"second")
                ])
                .is_err()
        );
        assert_eq!(fs::read(&first).unwrap(), b"old");
        assert_eq!(fs::read(&second).unwrap(), b"external");
    }

    #[test]
    fn second_write_failure_restores_first_file() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let first = root.join("first");
        let second = root.join("second");
        fs::write(&first, b"old").unwrap();
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store
            .apply_using(
                &[
                    prepare(&first, Some(b"old"), b"first"),
                    prepare(&second, None, b"second"),
                ],
                |index, _| {
                    if index == 1 {
                        Err(io::Error::other("fixture injected failure"))
                    } else {
                        Ok(())
                    }
                },
            )
            .unwrap();
        assert_eq!(receipt.state, TransactionState::Restored);
        assert_eq!(fs::read(&first).unwrap(), b"old");
        assert!(!second.exists());
    }

    #[test]
    fn rollback_keeps_external_edits_and_retains_recovery_journal() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let first = root.join("first");
        let second = root.join("second");
        fs::write(&first, b"old").unwrap();
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store
            .apply_using(
                &[
                    prepare(&first, Some(b"old"), b"first"),
                    prepare(&second, None, b"second"),
                ],
                |index, _| {
                    if index == 1 {
                        fs::write(&first, b"external")?;
                        Err(io::Error::other("fixture injected conflict"))
                    } else {
                        Ok(())
                    }
                },
            )
            .unwrap();
        assert_eq!(receipt.state, TransactionState::NeedsRecovery);
        assert_eq!(receipt.outstanding.len(), 1);
        assert_eq!(fs::read(&first).unwrap(), b"external");
        assert_eq!(store.pending().unwrap(), vec![receipt.transaction_id]);
        let retry = store.recover(receipt.transaction_id).unwrap();
        assert_eq!(retry.state, TransactionState::NeedsRecovery);
        assert_eq!(fs::read(&first).unwrap(), b"external");
    }

    #[test]
    fn undo_an_applied_plan_requires_approved_paths_and_fresh_preview() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let first = root.join("first");
        let second = root.join("second");
        fs::write(&first, b"original").unwrap();
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store
            .apply(&[
                prepare(&first, Some(b"original"), b"new"),
                prepare(&second, None, b"added"),
            ])
            .unwrap();
        assert!(
            store
                .plan_restore(receipt.transaction_id, std::slice::from_ref(&first))
                .is_err()
        );
        let allowed = [first.clone(), second.clone()];
        let plan = store
            .plan_restore(receipt.transaction_id, &allowed)
            .unwrap();
        assert_eq!(plan.targets[0].action, RestoreAction::RestoreFile);
        assert_eq!(plan.targets[1].action, RestoreAction::RemoveCreatedFile);
        assert_eq!(fs::read(&first).unwrap(), b"new");
        fs::write(&first, b"external").unwrap();
        assert!(store.apply_restore(&plan, &allowed).is_err());
        assert!(second.exists());
        let revised = store
            .plan_restore(receipt.transaction_id, &allowed)
            .unwrap();
        assert_eq!(revised.targets[0].action, RestoreAction::Conflict);
        let undone = store.apply_restore(&revised, &allowed).unwrap();
        assert_eq!(undone.state, TransactionState::NeedsRecovery);
        assert_eq!(fs::read(&first).unwrap(), b"external");
        assert!(!second.exists());
    }

    #[test]
    fn interrupted_journal_can_be_recovered_after_restart() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let target = root.join("settings");
        let store = TransactionStore::new(root.join("transactions"));
        let id = Uuid::new_v4();
        create_private_directory(&store.root).unwrap();
        let directory = store.root.join(id.to_string());
        create_private_directory(&directory).unwrap();
        write_new_private(&directory.join(backup_name(0)), b"before").unwrap();
        let journal = Journal {
            state: TransactionState::Applying,
            targets: vec![Target {
                path: target.clone(),
                before: Some(fingerprint(b"before")),
                after: Some(fingerprint(b"after")),
            }],
            outstanding: vec![],
            created_directories: vec![],
            retained_directories: vec![],
        };
        save_journal(&directory, &journal).unwrap();
        fs::write(&target, b"after").unwrap();
        let reopened = TransactionStore::new(store.root.clone());
        assert_eq!(reopened.pending().unwrap(), vec![id]);
        let preview = reopened
            .plan_restore(id, std::slice::from_ref(&target))
            .unwrap();
        assert_eq!(preview.targets[0].action, RestoreAction::RestoreFile);
        let receipt = reopened
            .apply_restore(&preview, std::slice::from_ref(&target))
            .unwrap();
        assert_eq!(receipt.state, TransactionState::Restored);
        assert_eq!(fs::read(&target).unwrap(), b"before");
        assert!(reopened.pending().unwrap().is_empty());
    }

    #[test]
    fn first_install_creates_only_previewed_parents_and_can_undo_them() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let profile = root.join("profile");
        let leaf = profile.join("codex");
        let file = leaf.join("config.toml");
        let change = prepare(&file, None, b"new");
        assert_eq!(change.create_directories, [profile.clone(), leaf.clone()]);
        assert!(!profile.exists());
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store.apply(&[change]).unwrap();
        assert_eq!(receipt.state, TransactionState::Applied);
        assert_eq!(fs::read(&file).unwrap(), b"new");
        let allowed = std::slice::from_ref(&file);
        let plan = store.plan_restore(receipt.transaction_id, allowed).unwrap();
        assert_eq!(
            plan.targets[1].action,
            RestoreAction::RemoveEmptyCreatedDirectory
        );
        assert_eq!(
            store.apply_restore(&plan, allowed).unwrap().state,
            TransactionState::Restored
        );
        assert!(!profile.exists());
    }

    #[test]
    fn a_directory_created_after_preview_is_not_adopted() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let profile = root.join("profile");
        let file = profile.join("settings");
        let change = prepare(&file, None, b"new");
        fs::create_dir(&profile).unwrap();
        let store = TransactionStore::new(root.join("transactions"));
        assert!(store.apply(&[change]).is_err());
        assert!(profile.is_dir());
        assert!(!file.exists());
    }

    #[test]
    fn undo_retains_a_new_directory_with_unrelated_files() {
        let temp = TempDir::new().unwrap();
        let root = temp.path().canonicalize().unwrap();
        let profile = root.join("profile");
        let file = profile.join("settings");
        let external = profile.join("other");
        let store = TransactionStore::new(root.join("transactions"));
        let receipt = store.apply(&[prepare(&file, None, b"new")]).unwrap();
        fs::write(&external, b"leave alone").unwrap();
        let allowed = std::slice::from_ref(&file);
        let plan = store.plan_restore(receipt.transaction_id, allowed).unwrap();
        let restored = store.apply_restore(&plan, allowed).unwrap();
        assert_eq!(restored.state, TransactionState::Restored);
        assert_eq!(restored.retained_directories, [profile]);
        assert_eq!(fs::read(external).unwrap(), b"leave alone");
        assert!(!file.exists());
    }
}

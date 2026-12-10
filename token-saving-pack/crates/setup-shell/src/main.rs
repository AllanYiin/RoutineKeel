#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::sync::Mutex;

use host_adapters::{DetectionRequest, Inventory, PreparedPlan, prepare_changes};
use pack_core::transaction::{RestorePlan, TransactionReceipt, TransactionStore};
use pack_core::usage::{UsageReport, UsageSource, read_usage};
use pack_core::{ChangePlan, FeatureChoice, SetupSnapshot};
use serde::Serialize;
use tauri::{AppHandle, Manager, State, ipc::Channel};

#[cfg(all(debug_assertions, feature = "desktop-fixture"))]
mod fixture {
    use std::path::{Path, PathBuf};

    pub fn root() -> &'static Path {
        static ROOT: std::sync::OnceLock<PathBuf> = std::sync::OnceLock::new();
        ROOT.get_or_init(|| {
            let requested = std::env::var_os("TSP_DESKTOP_FIXTURE")
                .map(PathBuf::from)
                .expect("desktop fixture requires TSP_DESKTOP_FIXTURE");
            let root = requested
                .canonicalize()
                .expect("fixture directory must exist");
            assert!(
                root.join(".tsp-desktop-fixture").is_file(),
                "desktop fixture marker is missing"
            );
            root
        })
    }
}

fn detect_inventory(
    request: DetectionRequest,
    runtime: Option<std::path::PathBuf>,
) -> Result<Inventory, &'static str> {
    #[cfg(all(debug_assertions, feature = "desktop-fixture"))]
    {
        Inventory::detect_desktop_fixture(fixture::root(), request, runtime)
    }
    #[cfg(not(all(debug_assertions, feature = "desktop-fixture")))]
    Inventory::detect_with_runtime(request, runtime)
}

fn bundled_runtime(app: &AppHandle) -> Option<std::path::PathBuf> {
    let filename = if cfg!(windows) { "tsp.exe" } else { "tsp" };
    if let Ok(resources) = app.path().resource_dir() {
        let packaged = resources.join("runtime").join(filename);
        if packaged.is_file() {
            return Some(packaged);
        }
    }
    #[cfg(debug_assertions)]
    {
        return std::env::current_exe().ok().and_then(|path| {
            let adjacent = path.parent()?.join(filename);
            adjacent.is_file().then_some(adjacent)
        });
    }
    #[cfg(not(debug_assertions))]
    None
}

fn allowed_settings() -> Result<Vec<std::path::PathBuf>, &'static str> {
    #[cfg(all(debug_assertions, feature = "desktop-fixture"))]
    return Ok(host_adapters::settings_targets_for_desktop_fixture(
        fixture::root(),
    ));
    #[cfg(not(all(debug_assertions, feature = "desktop-fixture")))]
    host_adapters::settings_targets_for_current_user().ok_or("找不到目前使用者設定目錄。")
}

fn data_directory(app: &AppHandle) -> Result<std::path::PathBuf, &'static str> {
    #[cfg(all(debug_assertions, feature = "desktop-fixture"))]
    {
        let _ = app;
        Ok(fixture::root().join("application-data"))
    }
    #[cfg(not(all(debug_assertions, feature = "desktop-fixture")))]
    app.path()
        .app_local_data_dir()
        .map_err(|_| "找不到 Pack 的本機設定目錄。")
}

#[derive(Default)]
struct SetupSession {
    inventory: Option<Inventory>,
    project_targets: Vec<std::path::PathBuf>,
    pending: Option<(PreparedPlan, Vec<FeatureChoice>)>,
    restore: Option<RestorePlan>,
    applying: bool,
}

impl SetupSession {
    fn restore_targets(&self) -> Result<Vec<std::path::PathBuf>, &'static str> {
        let mut allowed = allowed_settings()?;
        allowed.extend(self.project_targets.iter().cloned());
        Ok(allowed)
    }
}

#[derive(Default)]
struct SetupState(Mutex<SetupSession>);

#[derive(Clone, Serialize)]
#[serde(rename_all = "snake_case")]
enum Progress {
    Checking,
    Writing,
    Verified,
}

#[tauri::command]
async fn detect_hosts(
    app: AppHandle,
    state: State<'_, SetupState>,
    request: DetectionRequest,
) -> Result<SetupSnapshot, String> {
    let runtime = bundled_runtime(&app);
    let inventory =
        tauri::async_runtime::spawn_blocking(move || detect_inventory(request, runtime))
            .await
            .map_err(|_| "掃描程序未完成。請重試。")??;
    let view = inventory.snapshot.clone();
    let mut session = state.0.lock().map_err(|_| "無法保存本次掃描。")?;
    if session.applying {
        return Err("設定交易進行中。請等候結果。".into());
    }
    session.project_targets = inventory.approved_project_targets();
    session.inventory = Some(inventory);
    session.pending = None;
    session.restore = None;
    Ok(view)
}

#[tauri::command]
fn plan_changes(
    state: State<'_, SetupState>,
    snapshot_id: &str,
    choices: Vec<FeatureChoice>,
) -> Result<ChangePlan, String> {
    let mut session = state.0.lock().map_err(|_| "無法開啟本次掃描。")?;
    if session.applying {
        return Err("設定交易進行中。請等候結果。".into());
    }
    let inventory = session.inventory.as_ref().ok_or("請先掃描環境。")?;
    let prepared = prepare_changes(inventory, snapshot_id, &choices)?;
    let preview = prepared.preview.clone();
    session.pending = Some((prepared, choices));
    session.restore = None;
    Ok(preview)
}

#[tauri::command]
async fn apply_plan(
    app: AppHandle,
    state: State<'_, SetupState>,
    plan_id: String,
    progress: Channel<Progress>,
) -> Result<TransactionReceipt, String> {
    let data_dir = data_directory(&app)?;
    let _ = progress.send(Progress::Checking);
    let files = {
        let mut session = state.0.lock().map_err(|_| "無法取得套用許可。")?;
        if session.applying {
            return Err("設定交易進行中。請等候結果。".into());
        }
        let (approved, choices) = session.pending.take().ok_or("請先預覽本次變更。")?;
        if approved.preview.plan_id != plan_id || approved.files.is_empty() {
            return Err("此計畫已過期或沒有待套用的設定。".into());
        }
        let inventory = session.inventory.as_ref().ok_or("請重新掃描。")?;
        let current = prepare_changes(inventory, &approved.preview.snapshot_id, &choices)?;
        if current.files != approved.files {
            return Err("安裝內容已變更，請重新預覽。".into());
        }
        session.applying = true;
        approved.files
    };

    let result = tauri::async_runtime::spawn_blocking(move || {
        std::fs::create_dir_all(&data_dir).map_err(|_| "無法建立 Pack 的本機交易目錄。")?;
        let store = TransactionStore::new(data_dir.join("transactions"));
        let _ = progress.send(Progress::Writing);
        let receipt = store.apply(&files).map_err(|error| error.to_string())?;
        let _ = progress.send(Progress::Verified);
        Ok(receipt)
    })
    .await;

    let mut session = state
        .0
        .lock()
        .map_err(|_| "設定交易已結束。請重新開啟精靈。")?;
    session.applying = false;
    session.inventory = None;
    result.map_err(|_| "設定交易中斷。請保留安裝紀錄。")?
}

fn store_for(app: &AppHandle) -> Result<TransactionStore, String> {
    let directory = data_directory(app)?;
    Ok(TransactionStore::new(directory.join("transactions")))
}

#[tauri::command]
fn list_receipts(app: AppHandle) -> Result<Vec<TransactionReceipt>, String> {
    store_for(&app)?.recent().map_err(|error| error.to_string())
}

#[tauri::command]
async fn summarize_usage(
    source: UsageSource,
    path: std::path::PathBuf,
) -> Result<UsageReport, String> {
    if !path.is_absolute() {
        return Err("請指定本機 JSONL 檔案的絕對路徑。".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        read_usage(&path, source).map_err(|error| error.to_string())
    })
    .await
    .map_err(|_| "無法完成用量摘要。".to_owned())?
}

#[tauri::command]
fn plan_restore(
    app: AppHandle,
    state: State<'_, SetupState>,
    transaction_id: &str,
) -> Result<RestorePlan, String> {
    let id = transaction_id.parse().map_err(|_| "安裝紀錄識別碼無效。")?;
    let mut session = state.0.lock().map_err(|_| "無法開啟復原作業。")?;
    if session.applying {
        return Err("設定交易進行中。請等候結果。".into());
    }
    let plan = store_for(&app)?
        .plan_restore(id, &session.restore_targets()?)
        .map_err(|error| error.to_string())?;
    session.pending = None;
    session.restore = Some(plan.clone());
    Ok(plan)
}

#[tauri::command]
async fn apply_restore(
    app: AppHandle,
    state: State<'_, SetupState>,
    plan_id: String,
    progress: Channel<Progress>,
) -> Result<TransactionReceipt, String> {
    let store = store_for(&app)?;
    let _ = progress.send(Progress::Checking);
    let (approved, allowed) = {
        let mut session = state.0.lock().map_err(|_| "無法核對復原預覽。")?;
        if session.applying {
            return Err("設定交易進行中。請等候結果。".into());
        }
        let plan = session.restore.take().ok_or("請先預覽復原內容。")?;
        if plan.plan_id.to_string() != plan_id {
            return Err("復原預覽已過期。".into());
        }
        let allowed = session.restore_targets()?;
        session.applying = true;
        (plan, allowed)
    };
    let result = tauri::async_runtime::spawn_blocking(move || {
        let _ = progress.send(Progress::Writing);
        let applied = store
            .apply_restore(&approved, &allowed)
            .map_err(|error| error.to_string())?;
        let _ = progress.send(Progress::Verified);
        Ok(applied)
    })
    .await;
    let mut session = state.0.lock().map_err(|_| "復原已結束。請重新開啟精靈。")?;
    session.applying = false;
    session.inventory = None;
    result.map_err(|_| "復原程序中斷。請保留安裝紀錄。")?
}

fn main() {
    tauri::Builder::default()
        .setup(|app| {
            #[cfg(all(debug_assertions, feature = "desktop-fixture"))]
            {
                let _ = fixture::root();
                if let Some(window) = app.get_webview_window("main") {
                    window.hide()?;
                }
            }
            #[cfg(not(all(debug_assertions, feature = "desktop-fixture")))]
            let _ = app;
            Ok(())
        })
        .manage(SetupState::default())
        .invoke_handler(tauri::generate_handler![
            detect_hosts,
            plan_changes,
            apply_plan,
            list_receipts,
            summarize_usage,
            plan_restore,
            apply_restore
        ])
        .run(tauri::generate_context!())
        .expect("failed to start the Token Saving Pack setup window");
}

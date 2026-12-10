use pack_core::transaction::{FileChange, directories_to_create};
use pack_core::{ChangePlan, ChangePreview, FeatureChoice, FeatureState, HostId};

use crate::{
    detection::Inventory,
    settings::{NativeLimit, planned_budget_bytes},
};

pub fn plan_changes(
    inventory: &Inventory,
    snapshot_id: &str,
    choices: &[FeatureChoice],
) -> Result<ChangePlan, &'static str> {
    prepare_changes(inventory, snapshot_id, choices).map(|prepared| prepared.preview)
}

pub struct PreparedPlan {
    pub preview: ChangePlan,
    pub files: Vec<FileChange>,
}

pub fn prepare_changes(
    inventory: &Inventory,
    snapshot_id: &str,
    choices: &[FeatureChoice],
) -> Result<PreparedPlan, &'static str> {
    if inventory.snapshot.snapshot_id != snapshot_id {
        return Err("偵測結果已更新，請重新預覽。");
    }

    let mut changes = Vec::new();
    let mut files: Vec<FileChange> = Vec::new();
    let mut checked = Vec::new();
    let upgrades = inventory.module_upgrades().filter(|upgrade| {
        !choices.iter().any(|choice| {
            choice.host_id == upgrade.host_id && choice.feature_id == upgrade.feature_id
        })
    });
    for choice in choices.iter().copied().chain(upgrades) {
        let key = (choice.host_id, choice.feature_id);
        if checked.contains(&key) {
            return Err("同一個功能出現在多筆選擇中。");
        }
        checked.push(key);
        let Some(limit) = NativeLimit::for_feature(choice.feature_id) else {
            if let Some((file, change)) = prepare_module(inventory, &choice)? {
                files.push(file);
                changes.push(change);
            }
            continue;
        };
        let baseline = inventory
            .budget(choice.host_id, limit)
            .ok_or("尚未確認此助理的設定。")?;
        if baseline.managed && choice.enabled != (baseline.state == FeatureState::Enabled) {
            return Err("此選項由其他來源控制，或尚未驗證。");
        }
        let latest = inventory.recheck_budget(choice.host_id, limit);
        if latest.fingerprint != baseline.fingerprint
            || latest.state != baseline.state
            || latest.target != baseline.target
            || (!baseline.managed && latest.managed)
            || latest.amount != baseline.amount
            || latest.source != baseline.source
        {
            return Err("設定已變更，請重新掃描後再確認。");
        }
        let currently_on = latest.state == FeatureState::Enabled;
        if choice.enabled == currently_on {
            continue;
        }
        if latest.managed || latest.state == FeatureState::Unknown {
            return Err("此選項由其他來源控制，或狀態尚未確認。");
        }
        let host = choice.host_id;
        let key = limit.key(host);
        let next = choice.enabled.then_some(limit.baseline(host));
        let create_directories = directories_to_create(&latest.target)
            .map_err(|_| "無法驗證設定目錄，請檢查安裝位置。")?;
        if let Some(staged) = files.iter_mut().find(|file| file.path == latest.target) {
            if staged.expected != latest.fingerprint
                || staged.create_directories != create_directories
            {
                return Err("設定已變更，請重新掃描後再確認。");
            }
            let replacement =
                planned_budget_bytes(&latest, host, key, next, staged.replacement.as_deref())?;
            staged.replacement = Some(replacement);
        } else {
            let replacement = planned_budget_bytes(&latest, host, key, next, None)?;
            files.push(FileChange {
                path: latest.target.clone(),
                expected: latest.fingerprint,
                create_directories: create_directories.clone(),
                replacement: Some(replacement),
            });
        }
        changes.push(ChangePreview {
            host_id: choice.host_id,
            feature_id: choice.feature_id,
            path: latest.target,
            key: if host == HostId::ClaudeCode {
                format!("env.{key}")
            } else {
                key.to_owned()
            },
            previous: latest.amount,
            next,
            new_file: latest.fingerprint.is_none(),
            create_directories,
            python_binding: None,
        });
    }

    Ok(PreparedPlan {
        preview: ChangePlan {
            plan_id: uuid::Uuid::new_v4().to_string(),
            snapshot_id: snapshot_id.to_owned(),
            changes,
        },
        files,
    })
}

fn prepare_module(
    inventory: &Inventory,
    choice: &FeatureChoice,
) -> Result<Option<(FileChange, ChangePreview)>, &'static str> {
    let (baseline, latest, _) = inventory
        .module(choice.host_id, choice.feature_id)
        .ok_or("尚未確認此功能。")?;
    if *baseline != latest {
        return Err("模組或依賴狀態已變更，請重新掃描。");
    }
    let installed = latest.status.state == FeatureState::Enabled;
    let upgrade = choice.enabled && latest.needs_update();
    if choice.enabled == installed && !upgrade {
        return Ok(None);
    }
    if latest.status.managed || latest.status.state == FeatureState::Unknown {
        return Err("此模組路徑由其他來源控制，或尚未確認依賴。");
    }
    let create_directories =
        directories_to_create(&latest.target).map_err(|_| "無法驗證模組路徑。")?;
    let key = latest
        .target
        .file_name()
        .and_then(|name| name.to_str())
        .unwrap_or("SKILL.md")
        .to_owned();
    Ok(Some((
        FileChange {
            path: latest.target.clone(),
            expected: latest.fingerprint,
            create_directories: create_directories.clone(),
            replacement: choice.enabled.then_some(latest.payload),
        },
        ChangePreview {
            host_id: choice.host_id,
            feature_id: choice.feature_id,
            path: latest.target,
            key,
            previous: installed.then_some(1),
            next: choice.enabled.then_some(1),
            new_file: !installed,
            create_directories,
            python_binding: choice
                .enabled
                .then_some(latest.status.python_binding)
                .flatten(),
        },
    )))
}

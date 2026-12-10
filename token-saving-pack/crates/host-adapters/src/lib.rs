mod detection;
mod edit;
mod environment;
mod modules;
mod preview;
mod settings;
mod venv;

pub use detection::{DetectionRequest, Inventory};
pub use preview::{PreparedPlan, plan_changes, prepare_changes};

pub fn settings_targets_for_current_user() -> Option<Vec<std::path::PathBuf>> {
    let env = environment::Environment::from_current_user()?;
    Some(modules::restorable_targets(&env))
}

#[cfg(all(debug_assertions, feature = "desktop-fixture"))]
pub fn settings_targets_for_desktop_fixture(root: &std::path::Path) -> Vec<std::path::PathBuf> {
    modules::restorable_targets(&environment::Environment::desktop_fixture(root))
}

//! The M1-Music product release channel is separate from upstream source mirrors.
pub const REPOSITORY: &str = "MS0081/ACE-Music-V1-Flash";
pub const MANIFEST_URL: &str =
    "https://github.com/MS0081/ACE-Music-V1-Flash/releases/latest/download/latest.json";
/// Enable only after a distinct M1-Music signing key and signed release are verified.
pub const READY: bool = false;
pub const DISABLED_REASON: &str = "M1-Music signed update channel is not configured";
/// Product-scoped settings; prior ACE preferences do not activate M1 updates.
pub const AUTO: &str = "m1_check_updates";
pub const AUTO_DOWNLOAD: &str = "m1_auto_download_updates";
pub const SKIPPED: &str = "m1_skipped_update";

fn allows(ready: bool, opted_in: bool) -> bool {
    ready && opted_in
}

pub fn enabled(opted_in: bool) -> bool {
    allows(READY, opted_in)
}

pub fn require_ready() -> Result<(), &'static str> {
    if READY { Ok(()) } else { Err(DISABLED_REASON) }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn unconfigured_channel_is_closed_even_with_saved_opt_ins() {
        assert!(!READY);
        assert!(!enabled(false));
        assert!(!enabled(true));
        assert_eq!(require_ready(), Err(DISABLED_REASON));
    }
    #[test]
    fn configured_channel_remains_opt_in() {
        assert!(!allows(false, false));
        assert!(!allows(false, true));
        assert!(!allows(true, false));
        assert!(allows(true, true));
    }
    #[test]
    fn preferences_do_not_inherit_upstream_opt_ins() {
        assert_eq!(AUTO, "m1_check_updates");
        assert_eq!(AUTO_DOWNLOAD, "m1_auto_download_updates");
        assert_eq!(SKIPPED, "m1_skipped_update");
    }

    #[test]
    fn release_url_is_owned_by_m1() {
        assert_eq!(REPOSITORY, "MS0081/ACE-Music-V1-Flash");
        assert_eq!(
            MANIFEST_URL,
            format!("https://github.com/{REPOSITORY}/releases/latest/download/latest.json")
        );
        assert!(!MANIFEST_URL.contains("github.com/ACE-Music/"));
    }
}

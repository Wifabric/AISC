#[derive(Debug, PartialEq, Eq)]
pub(crate) enum CloseAction {
    Hide,
    CloseWindow,
    Exit,
}

pub(crate) fn window_close(
    label: &str,
    minimize_to_tray: bool,
    windows: usize,
    proxy_enabled: bool,
) -> CloseAction {
    if minimize_to_tray && (label == "main" || windows == 1) {
        CloseAction::Hide
    } else if windows > 1 && (label != "main" || proxy_enabled) {
        // Preserve the original main-window quit action without a shared proxy.
        CloseAction::CloseWindow
    } else {
        CloseAction::Exit
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn window_close_keeps_shared_service_until_complete_exit() {
        use CloseAction::*;
        assert_eq!(window_close("main", true, 1, true), Hide);
        assert_eq!(window_close("ws-1", true, 2, true), CloseWindow);
        assert_eq!(window_close("main", false, 2, true), CloseWindow);
        assert_eq!(window_close("ws-1", false, 1, true), Exit);
        assert_eq!(window_close("main", false, 1, true), Exit);
        assert_eq!(window_close("main", false, 2, false), Exit);
    }
}

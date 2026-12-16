import { useCallback, useEffect, useRef } from "react";
import { useBlocker, useLocation } from "react-router";
import { useI18n } from "@/lib/i18n/client";
import { ConfirmDialog } from "./dialog";

/**
 * Asks before leaving a page with unsaved changes: links inside the app open a confirmation,
 * closing or reloading the tab gets the browser's own warning. Call allowLeave() right before
 * navigating away on purpose (after saving); it lets that one navigation through.
 */
export function useLeaveGuard(dirty: boolean) {
  const leaving = useRef(false);
  const location = useLocation();
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => dirty && !leaving.current && currentLocation.pathname !== nextLocation.pathname,
  );

  // A page that stays after its own navigation (a new week getting its address) is guarded again.
  useEffect(() => {
    leaving.current = false;
  }, [location.key]);

  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [dirty]);

  const allowLeave = useCallback(() => {
    leaving.current = true;
  }, []);

  return { blocker, allowLeave };
}

export function LeaveDialog({ blocker, text }: { blocker: ReturnType<typeof useBlocker>; text: string }) {
  const { t } = useI18n();
  return (
    <ConfirmDialog
      open={blocker.state === "blocked"}
      onClose={() => blocker.reset?.()}
      title={t("unsaved.title")}
      confirmLabel={t("unsaved.leave")}
      cancelLabel={t("unsaved.stay")}
      onConfirm={() => blocker.proceed?.()}
    >
      <p>{text}</p>
    </ConfirmDialog>
  );
}

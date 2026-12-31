import { ReactNode, useEffect, useId, useRef, useState } from "react";
import { useApp } from "../context";
import { errorMessage } from "../lib/format";
import { OpenDialog, trackDialog } from "../router";
import { Icon } from "./Icon";

interface DialogProps {
  title: string;
  subtitle?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  aside?: ReactNode;
  size?: "sm" | "md" | "lg";
  busy?: boolean;
}

// Native <dialog>: focus trap and backdrop come from the browser. `busy` blocks closing mid-save.
// Close, Escape and Back ask first when a form field was edited. Cancel buttons call onClose directly and do not ask.
export function Dialog({ title, subtitle, onClose, children, footer, aside, size = "md", busy = false }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const { openConfirm } = useApp();
  const tracked = useRef<OpenDialog>({ close: onClose, edited: false }).current;

  function requestClose() {
    if (busy) return;
    if (!tracked.edited) onClose();
    else openConfirm({ title: "Discard this entry?", message: "What you entered is not saved.", confirmLabel: "Discard", danger: true, onConfirm: onClose });
  }
  tracked.close = requestClose;
  useEffect(() => trackDialog(tracked), [tracked]);

  useEffect(() => {
    const dialog = ref.current;
    const opener = document.activeElement as HTMLElement | null;
    if (dialog && !dialog.open) {
      // Chrome closes a dialog on a repeated Escape or Android Back even when the cancel event is prevented, which
      // would hide typed data. router.ts handles both keys instead.
      dialog.setAttribute("closedby", "none");
      dialog.showModal();
      // Keep initial focus away from inputs so opening a dialog never opens a date picker or keyboard.
      (dialog.querySelector<HTMLElement>("[data-autofocus]") ?? dialog.querySelector<HTMLElement>(".dlg-title h2"))?.focus({ preventScroll: true });
    }
    return () => {
      if (dialog?.open) dialog.close();
      opener?.focus?.();
    };
  }, []);

  return (
    <dialog
      ref={ref}
      className={`dlg dlg-${size}${aside ? " has-aside" : ""}`}
      aria-labelledby={titleId}
      aria-busy={busy}
      onCancel={(event) => {
        event.preventDefault();
        requestClose();
      }}
    >
      <header className="dlg-h">
        <div className="dlg-title">
          <h2 id={titleId} tabIndex={-1}>{title}</h2>
          {subtitle && <p className="sub">{subtitle}</p>}
        </div>
        <kbd className="hide-touch">Esc</kbd>
        <button className="btn btn-g icon-btn" type="button" onClick={requestClose} disabled={busy} aria-label="Close">
          <Icon name="close" />
        </button>
      </header>
      <div className="dlg-b">
        <div className="dlg-main" onInput={(event) => { if ((event.target as HTMLInputElement).form) tracked.edited = true; }}>{children}</div>
        {aside && <aside className="dlg-aside" aria-label="Summary">{aside}</aside>}
      </div>
      {footer && <footer className="dlg-f">{footer}</footer>}
    </dialog>
  );
}

interface ConfirmProps {
  title: string;
  message: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  onConfirm: () => Promise<void> | void;
  onClose: () => void;
}

export function ConfirmDialog({ title, message, confirmLabel, danger, onConfirm, onClose }: ConfirmProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function confirm() {
    setBusy(true);
    setError("");
    try {
      await onConfirm();
      onClose();
    } catch (exc) {
      setError(errorMessage(exc));
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={title}
      size="sm"
      busy={busy}
      onClose={onClose}
      footer={
        <>
          <button className="btn btn-s" type="button" onClick={onClose} disabled={busy} data-autofocus>Cancel</button>
          <button className={`btn ${danger ? "btn-danger" : "btn-p"}`} type="button" onClick={confirm} disabled={busy}>
            {busy ? "Working…" : confirmLabel}
          </button>
        </>
      }
    >
      <p className="confirm-msg">{message}</p>
      {error && <p className="form-error" role="alert">{error}</p>}
    </Dialog>
  );
}

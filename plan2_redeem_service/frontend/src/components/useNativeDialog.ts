import { useCallback, useEffect, useRef, type MouseEvent, type PointerEvent } from "react";

interface UseNativeDialogOptions {
  open: boolean;
  busy?: boolean;
  onClose: () => void;
}

function isPointOutsideDialog(dialog: HTMLDialogElement, clientX: number, clientY: number): boolean {
  const rect = dialog.getBoundingClientRect();
  return (
    clientX < rect.left ||
    clientX > rect.right ||
    clientY < rect.top ||
    clientY > rect.bottom
  );
}

export function useNativeDialog({ open, busy = false, onClose }: UseNativeDialogOptions) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const programmaticCloseRef = useRef(false);
  const pointerDownOutsideRef = useRef(false);
  const openRef = useRef(open);
  const busyRef = useRef(busy);
  const onCloseRef = useRef(onClose);

  openRef.current = open;
  busyRef.current = busy;
  onCloseRef.current = onClose;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      if (!dialog.open && typeof dialog.showModal === "function") {
        dialog.showModal();
      }
    } else if (dialog.open) {
      programmaticCloseRef.current = true;
      dialog.close();
    }
  }, [open]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    const handleCancel = (event: Event) => {
      event.preventDefault();
      if (busyRef.current) return;
      onCloseRef.current();
    };

    const handleClose = () => {
      dialog.returnValue = "";
      if (programmaticCloseRef.current) {
        programmaticCloseRef.current = false;
        return;
      }
      if (busyRef.current && openRef.current) {
        if (typeof dialog.showModal === "function") {
          dialog.showModal();
        }
        return;
      }
      if (openRef.current) {
        onCloseRef.current();
      }
    };

    dialog.addEventListener("cancel", handleCancel);
    dialog.addEventListener("close", handleClose);
    return () => {
      dialog.removeEventListener("cancel", handleCancel);
      dialog.removeEventListener("close", handleClose);
    };
  }, []);

  const handlePointerDown = useCallback((event: PointerEvent<HTMLDialogElement>) => {
    const dialog = dialogRef.current;
    if (!dialog || event.target !== dialog) {
      pointerDownOutsideRef.current = false;
      return;
    }
    pointerDownOutsideRef.current = isPointOutsideDialog(dialog, event.clientX, event.clientY);
  }, []);

  const handleClick = useCallback((event: MouseEvent<HTMLDialogElement>) => {
    const startedOutside = pointerDownOutsideRef.current;
    pointerDownOutsideRef.current = false;
    if (busyRef.current || !startedOutside) return;
    const dialog = dialogRef.current;
    if (!dialog || event.target !== dialog) return;
    if (isPointOutsideDialog(dialog, event.clientX, event.clientY)) {
      onCloseRef.current();
    }
  }, []);

  const requestClose = useCallback(() => {
    if (busyRef.current) return;
    onCloseRef.current();
  }, []);

  return {
    dialogRef,
    handlePointerDown,
    handleClick,
    requestClose,
  };
}

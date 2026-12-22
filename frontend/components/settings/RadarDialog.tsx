"use client";

import { useEffect, useRef, type ReactNode } from "react";
import "./terminal.css";

export default function RadarDialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className="m-app radar-dialog" role="dialog" aria-label={title} onCancel={event => { event.preventDefault(); onClose(); }}>
    <div className="firstrun-bar"><span>{title}</span><button type="button" aria-label="Cerrar" onClick={onClose}>Cerrar ×</button></div>
    <div className="m-main">{children}</div>
  </dialog>;
}

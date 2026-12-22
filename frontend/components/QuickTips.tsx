"use client";

import { useLayoutEffect, useRef, useState } from "react";

const TIPS = [
  [".map-view-toggle", "Explora el mapa", "Elige un distrito, explora Perú o busca trabajo remoto en Mundo. Radar muestra distancias aproximadas desde un punto."],
  ['[aria-controls="radar-controls-panel"]', "Encuentra lo que te interesa", "Filtra por puesto, mercado, área, fecha o modalidad. En Más filtros puedes elegir sueldo, experiencia y competencias."],
  [".offer-scroll-heading", "Organiza tus ofertas", "Abre la oferta para revisar requisitos. ★ guarda, el ojo oculta y ✓ Postulé registra un envío que ya hiciste. No envía la solicitud."],
  ['.mode-rail [aria-label="Análisis"]', "Compara el mercado", "Análisis muestra sueldos, competencias y experiencia para tu selección. Tus favoritos y ofertas ocultas no cambian las cifras."],
  ['.mode-rail [aria-label="Mi búsqueda"]', "Sigue cada proceso", "En Mi búsqueda registra contactos, pruebas, entrevistas u ofertas. Guarda el próximo paso o archiva el proceso. Usa el icono de radar para actualizar ofertas. El barrido se mueve mientras busca; pasa el mouse sobre el icono para ver el progreso."],
];

export default function QuickTips({ onFinish }: { onFinish: () => void }) {
  const [step, setStep] = useState(0);
  const ref = useRef<HTMLDialogElement>(null);
  const [selector, title, text] = TIPS[step];
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    const target = document.querySelector(selector);
    function position() {
      const rect = target?.getBoundingClientRect();
      if (!rect) return;
      dialog.style.setProperty("--tip-x", `${rect.left - 4}px`);
      dialog.style.setProperty("--tip-y", `${rect.top - 4}px`);
      dialog.style.setProperty("--tip-w", `${rect.width + 8}px`);
      dialog.style.setProperty("--tip-h", `${rect.height + 8}px`);
      const x = Math.min(rect.left, window.innerWidth - dialog.offsetWidth - 12);
      const y = rect.bottom + 16 + dialog.offsetHeight < window.innerHeight ? rect.bottom + 16 : rect.top - dialog.offsetHeight - 16;
      dialog.style.left = `${Math.max(12, x)}px`;
      dialog.style.top = `${Math.max(12, y)}px`;
    }
    position();
    window.addEventListener("resize", position);
    return () => window.removeEventListener("resize", position);
  }, [selector]);
  return <dialog ref={ref} className="radar-tip" role="dialog" aria-label="Guía rápida de Radar" onCancel={onFinish}>
    <div aria-live="polite"><small>{step + 1} / {TIPS.length}</small><h3>{title}</h3><p>{text}</p></div>
    <button onClick={onFinish}>Omitir</button>
    {step > 0 && <button onClick={() => setStep(step - 1)}>Atrás</button>}
    <button onClick={() => step + 1 === TIPS.length ? onFinish() : setStep(step + 1)}>{step + 1 === TIPS.length ? "Listo" : "Siguiente"}</button>
  </dialog>;
}

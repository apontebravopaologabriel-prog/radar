"use client";

import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { api, type Career, type MeProfile } from "../../lib/desktop-api";

const LEVELS = [["basic", "Básico"], ["intermediate", "Medio"], ["advanced", "Alto"]] as const;
const LEVEL_LABEL: Record<string, string> = { basic: "Básico", intermediate: "Medio", advanced: "Alto", none: "—" };
const MODES = [["onsite", "Presencial"], ["hybrid", "Híbrido"], ["remote", "Remoto"]] as const;
const CONTACT = [["email", "Correo"], ["phone", "Teléfono"], ["linkedin", "LinkedIn"]] as const;
const UNDO_MS = 9000;

type Toast = { text: string; undo?: Record<string, unknown>; warnings: string[] };

function norm(value: string) {
  return value.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
}

function SuggestInput({ value, onChange, onSelect, onBlur, onKeyDown, suggestions, placeholder, maxLength, ariaLabel }: {
  value: string; onChange: (value: string) => void; onSelect: (value: string) => void;
  onBlur?: () => void; onKeyDown?: (event: KeyboardEvent<HTMLInputElement>) => void;
  suggestions?: string[]; placeholder?: string; maxLength?: number; ariaLabel?: string;
}) {
  const [open, setOpen] = useState(false);
  const query = norm(value.trim());
  const matches = (suggestions ?? []).filter((item) => !query || norm(item).includes(query)).slice(0, 8);
  return (
    <div className="set-suggest">
      <input value={value} maxLength={maxLength} placeholder={placeholder} aria-label={ariaLabel}
        onFocus={() => setOpen(true)}
        onChange={(e) => { onChange(e.target.value); setOpen(true); }}
        onBlur={() => { setOpen(false); onBlur?.(); }}
        onKeyDown={(e) => {
          if (e.key === "Escape") setOpen(false);
          onKeyDown?.(e);
        }} />
      {open && matches.length > 0 && (
        <ul className="set-suggest-menu" role="listbox">
          {matches.map((option) => (
            <li key={option}>
              <button type="button" onMouseDown={(e) => { e.preventDefault(); onSelect(option); setOpen(false); }}>{option}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Campo de una línea o de varias que guarda al salir (Enter en una línea). Si el servidor lo rechaza, se remonta con el valor real. */
function Field({ label, value, onCommit, multiline, suggestions, placeholder, maxLength }: {
  label: string; value: string; onCommit: (value: string) => void; multiline?: boolean; suggestions?: string[]; placeholder?: string; maxLength?: number;
}) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  const commit = (raw = draft) => { const next = raw.trim(); if (next !== value) onCommit(next); };
  return (
    <label className="set-field">
      <span>{label}</span>
      {multiline
        ? <textarea rows={3} value={draft} maxLength={maxLength} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} onBlur={() => commit()} />
        : suggestions
          ? <SuggestInput value={draft} suggestions={suggestions} maxLength={maxLength} placeholder={placeholder}
              onChange={setDraft} onSelect={(picked) => { setDraft(picked); commit(picked); }} onBlur={() => commit()}
              onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") { setDraft(value); e.currentTarget.blur(); } }} />
          : <input value={draft} maxLength={maxLength} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} onBlur={() => commit()}
              onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") { setDraft(value); e.currentTarget.blur(); } }} />}
    </label>
  );
}

/** Lista de etiquetas con quitar (×) y autocompletado anclado al campo. */
function Chips({ label, items, suggestions, onAdd, onRemove, placeholder }: {
  label: string; items: string[]; suggestions?: string[]; onAdd: (value: string) => void; onRemove: (value: string) => void; placeholder: string;
}) {
  const [draft, setDraft] = useState("");
  const add = (raw = draft) => { const next = raw.trim(); if (next) { onAdd(next); setDraft(""); } };
  const remaining = suggestions?.filter((option) => !items.includes(option));
  return (
    <div className="set-field">
      <span>{label}</span>
      <ul className="set-chips">
        {items.map((item) => <li key={item}><span>{item}</span><button type="button" aria-label={`Quitar ${item}`} onClick={() => onRemove(item)}>×</button></li>)}
        {items.length === 0 && <li className="set-empty">ninguno todavía</li>}
      </ul>
      <SuggestInput value={draft} suggestions={remaining} placeholder={placeholder}
        onChange={setDraft} onSelect={(picked) => add(picked)} onBlur={() => add()}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} />
    </div>
  );
}

export default function ProfileTab({ career, onError, section = "all", middle }: {
  career: Career; onError: (e: unknown) => void; section?: "all" | "cv" | "preferences"; middle?: ReactNode;
}) {
  const [me, setMe] = useState<MeProfile | null>(null);
  const [places, setPlaces] = useState<string[]>([]);
  const [toast, setToast] = useState<Toast | null>(null);
  const [version, setVersion] = useState(0);
  const [newSkill, setNewSkill] = useState("");
  const [newLevel, setNewLevel] = useState("basic");
  const timer = useRef<number | undefined>(undefined);

  const load = useCallback(() => api.me().then(setMe).catch(onError), [onError]);
  useEffect(() => {
    void load();
    api.places().then((c) => setPlaces(c.groups.flatMap((g) => g.places))).catch(onError);
    return () => window.clearTimeout(timer.current);
  }, [load, onError]);

  const flash = (next: Toast) => {
    window.clearTimeout(timer.current);
    setToast(next);
    timer.current = window.setTimeout(() => setToast(null), UNDO_MS);
  };
  const save = async (fields: Record<string, unknown>, isUndo = false) => {
    try {
      const result = await api.patchMe(fields);
      setMe(result.profile);
      if (result.changed.length) flash(isUndo ? { text: "Cambio deshecho", warnings: [] } : { text: "Guardado", undo: result.undo, warnings: result.warnings });
      else if (result.warnings.length) flash({ text: "Sin cambios", warnings: result.warnings });
    } catch (error) {
      onError(error);
      setVersion((current) => current + 1); // remonta los campos con el valor que sí quedó guardado
      void load();
    }
  };

  if (!me) return <p className="m-empty">Cargando…</p>;
  const skillNames = career.skills.filter((skill) => skill.type !== "soft").map((skill) => skill.name).filter((name) => !(name in me.skills));
  const areaOptions = [...career.areas.core, ...career.areas.adjacent].filter((area) => !me.areas.includes(area));
  const skillEntries = Object.entries(me.skills).filter(([, level]) => level !== "none");
  const toggleMode = (mode: string) => void save({ work_modes: me.work_modes.includes(mode) ? me.work_modes.filter((m) => m !== mode) : [...me.work_modes, mode] });
  const showCv = section === "all" || section === "cv";
  const showPrefs = section === "all" || section === "preferences";

  const skillsBlock = (
    <>
      <p className="m-sub">Tu nivel declarado alimenta el encaje y el plan de cierre. Lo que demuestres con proyectos o certificados se mide aparte, en CVs.</p>
      <ul className="set-skills">
        {skillEntries.map(([name, level]) => (
          <li key={name}>
            <span>{name}</span>
            <select value={level} aria-label={`Nivel de ${name}`} onChange={(e) => void save({ skills: { [name]: e.target.value } })}>
              {LEVELS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              {!LEVELS.some(([value]) => value === level) && <option value={level}>{LEVEL_LABEL[level] ?? level}</option>}
            </select>
            <button type="button" aria-label={`Quitar ${name}`} onClick={() => void save({ skills: { [name]: "remove" } })}>✕</button>
          </li>
        ))}
        {skillEntries.length === 0 && <li className="set-empty">Aún no declaraste ninguna.</li>}
      </ul>
      <form className="set-add-skill" onSubmit={(e) => { e.preventDefault(); const name = newSkill.trim(); if (name) { void save({ skills: { [name]: newLevel } }); setNewSkill(""); } }}>
        <SuggestInput value={newSkill} suggestions={skillNames} placeholder="Añadir una skill" ariaLabel="Añadir una skill"
          onChange={setNewSkill} onSelect={(picked) => setNewSkill(picked)} />
        <select value={newLevel} aria-label="Nivel de la nueva skill" onChange={(e) => setNewLevel(e.target.value)}>{LEVELS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select>
        <button type="submit">Añadir</button>
      </form>
    </>
  );

  return (
    <div className="set-profile" key={version}>
      {showCv && <>
        <header className="set-identity">
          <div className="set-identity-fields">
            <Field label="Nombre" value={me.name} maxLength={80} onCommit={(value) => void save({ name: value })} />
            <Field label="Titular" value={me.headline} maxLength={200} placeholder="Ej. Ingeniería Industrial · Datos y procesos" onCommit={(value) => void save({ headline: value })} />
            <Field label="Distrito donde vives" value={me.home_district} suggestions={places} maxLength={60} placeholder="Radar mide la distancia a cada oferta desde aquí" onCommit={(value) => void save({ home_district: value })} />
          </div>
        </header>

        <div className="set-progress" role="status" aria-label={`Perfil completo al ${me.completeness.percent}%`}>
          <div className="set-progress-bar"><i style={{ width: `${me.completeness.percent}%` }} /></div>
          <p className="set-log">{me.completeness.percent === 100 ? "perfil completo" : `perfil ${me.completeness.percent}% — falta: ${me.completeness.missing.map((item) => item.label.toLowerCase()).join(", ")}`}</p>
          {me.completeness.missing.slice(0, 2).map((item) => <p key={item.key} className="set-why">{item.label}: {item.why}</p>)}
        </div>

        <details className="mycv-section">
          <summary>Sobre mí y contacto</summary>
          <Field label="Resumen (el párrafo «Perfil» de tu CV)" value={me.summary} multiline maxLength={600} onCommit={(value) => void save({ summary: value })} />
          <Field label="Formación en una línea" value={me.education} maxLength={300} onCommit={(value) => void save({ education: value })} />
          <div className="set-grid">
            {CONTACT.map(([key, label]) => <Field key={key} label={label} value={me.contact[key] ?? ""} maxLength={120} onCommit={(value) => void save({ contact: { [key]: value } })} />)}
          </div>
        </details>

        {middle}

        {section === "cv" ? (
          <details className="mycv-section">
            <summary>Skills · {skillEntries.length}</summary>
            {skillsBlock}
          </details>
        ) : (
          <section className="set-section">
            <h2>Skills <b>{skillEntries.length}</b></h2>
            {skillsBlock}
          </section>
        )}
      </>}

      {showPrefs && (
        <section className="set-section">
          <div className="set-section-head">
            <h2>Qué buscas</h2>
            <details className="set-info"><summary aria-label="Cómo se usa Qué buscas">ⓘ</summary><p>Define tus áreas principales en el Mapa y alimenta el puntaje de encaje. El agente MCP también edita estos campos.</p></details>
          </div>
          <Chips label="Áreas objetivo" items={me.areas} suggestions={areaOptions} placeholder="Añadir un área y Enter"
            onAdd={(value) => void save({ areas_add: [value] })} onRemove={(value) => void save({ areas_remove: [value] })} />
          <Chips label="Lugares donde buscas" items={me.locations} suggestions={places} placeholder="Añadir un distrito o ciudad y Enter"
            onAdd={(value) => void save({ locations_add: [value] })} onRemove={(value) => void save({ locations_remove: [value] })} />
          <div className="set-field">
            <span>Modalidad</span>
            <div className="set-modes" role="group" aria-label="Modalidad de trabajo">
              {MODES.map(([value, label]) => <button key={value} type="button" aria-pressed={me.work_modes.includes(value)} className={me.work_modes.includes(value) ? "active" : ""} onClick={() => toggleMode(value)}>{label}</button>)}
            </div>
          </div>
        </section>
      )}

      {showCv && <p className="set-footnote">Los cambios se guardan al salir de cada campo y puedes deshacer el último.</p>}

      {toast && (
        <div className="set-toast" role="status">
          <span>{toast.text}{toast.warnings.length > 0 && ` · ${toast.warnings[0]}`}</span>
          {toast.undo && <button type="button" onClick={() => { const undo = toast.undo; setToast(null); if (undo) void save(undo, true); }}>Deshacer</button>}
        </div>
      )}
    </div>
  );
}

"use client";

// Small UI kit: icons, a listbox dropdown, an action menu, a switch and a number stepper.

import { ReactNode, useEffect, useId, useRef, useState } from "react";

// ---------- icons (24px grid, stroked) ----------

const PATHS: Record<string, ReactNode> = {
  chevron: <path d="m6 9 6 6 6-6" />,
  check: <path d="M20 6 9 17l-5-5" />,
  play: <path d="M7 4.5v15l12.5-7.5z" fill="currentColor" stroke="none" />,
  stop: <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none" />,
  undo: <><path d="M9 14 4 9l5-5" /><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11" /></>,
  more: <><circle cx="5" cy="12" r="1.4" fill="currentColor" /><circle cx="12" cy="12" r="1.4" fill="currentColor" /><circle cx="19" cy="12" r="1.4" fill="currentColor" /></>,
  download: <><path d="M12 4v11" /><path d="m7 10 5 5 5-5" /><path d="M5 20h14" /></>,
  upload: <><path d="M12 20V9" /><path d="m7 14 5-5 5 5" /><path d="M5 4h14" /></>,
  trash: <><path d="M4 7h16" /><path d="M10 11v6M14 11v6" /><path d="M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12" /><path d="M9 7V4h6v3" /></>,
  left: <><path d="M19 12H5" /><path d="m11 18-6-6 6-6" /></>,
  right: <><path d="M5 12h14" /><path d="m13 6 6 6-6 6" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  minus: <path d="M5 12h14" />,
  x: <path d="M18 6 6 18M6 6l12 12" />,
  search: <><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></>,
  refresh: <><path d="M20 11a8 8 0 0 0-14.3-4.9L4 8" /><path d="M4 4v4h4" /><path d="M4 13a8 8 0 0 0 14.3 4.9L20 16" /><path d="M20 20v-4h-4" /></>,
  cloud: <path d="M7 19a5 5 0 0 1-.6-9.96A6.5 6.5 0 0 1 19 9.5 4.75 4.75 0 0 1 17.5 19z" />,
  archive: <><rect x="3" y="4" width="18" height="5" rx="1.5" /><path d="M5 9v9a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9" /><path d="M10 13h4" /></>,
  folder: <path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />,
  text: <><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5" /><path d="M9 13h6M9 17h4" /></>,
  scan: <><path d="M4 8V6a2 2 0 0 1 2-2h2M16 4h2a2 2 0 0 1 2 2v2M20 16v2a2 2 0 0 1-2 2h-2M8 20H6a2 2 0 0 1-2-2v-2" /><path d="M8 12h8" /></>,
  convert: <><path d="M4 9h13l-4-4" /><path d="M20 15H7l4 4" /></>,
  tag: <><path d="M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9z" /><circle cx="7.5" cy="7.5" r="1.3" fill="currentColor" /></>,
  fields: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M7 9h4M7 13h10M7 17h7" /></>,
  summary: <><path d="M4 6h16M4 10h16M4 14h10M4 18h7" /></>,
  shield: <><path d="M12 3 4.5 6v5.5c0 4.6 3.2 8.4 7.5 9.5 4.3-1.1 7.5-4.9 7.5-9.5V6z" /><path d="m9 12 2 2 4-4" /></>,
  sheet: <><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M4 9h16M4 15h16M10 3v18" /></>,
  alert: <><path d="M12 3 2 20h20z" /><path d="M12 10v4" /><circle cx="12" cy="17" r=".9" fill="currentColor" /></>,
  info: <><path d="M12 16v-4" /><circle cx="12" cy="8.5" r="1" fill="currentColor" stroke="none" /></>,
  ok: <><circle cx="12" cy="12" r="9" /><path d="m8 12 3 3 5-6" /></>,
  terminal: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="m7 9 3 3-3 3M13 15h4" /></>,
  history: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5" /><path d="M12 7v5l3 2" /></>,
  grip: <><circle cx="9" cy="6" r="1.2" fill="currentColor" /><circle cx="15" cy="6" r="1.2" fill="currentColor" /><circle cx="9" cy="12" r="1.2" fill="currentColor" /><circle cx="15" cy="12" r="1.2" fill="currentColor" /><circle cx="9" cy="18" r="1.2" fill="currentColor" /><circle cx="15" cy="18" r="1.2" fill="currentColor" /></>,
  flow: <><rect x="3" y="4" width="6" height="6" rx="1.5" /><rect x="15" y="14" width="6" height="6" rx="1.5" /><path d="M9 7h4a2 2 0 0 1 2 2v5" /></>,
  link: <><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" /></>,
};

export const STEP_ICON: Record<string, string> = {
  onedrive: "cloud", zip: "archive", folder: "folder", extract: "text", ocr: "scan", convert: "convert",
  classify: "tag", fields: "fields", summary: "summary", checks: "shield", report: "sheet",
};

export function Icon({ name, size = 16, className }: { name: string; size?: number; className?: string }) {
  return (
    <svg
      className={`icon${className ? ` ${className}` : ""}`}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name] ?? PATHS.text}
    </svg>
  );
}

/** Close a popover on a click outside it or on Escape. */
function useDismiss(open: boolean, root: React.RefObject<HTMLElement | null>, close: () => void) {
  const closeRef = useRef(close);
  closeRef.current = close;
  useEffect(() => {
    if (!open) return;
    function down(e: PointerEvent) {
      if (!root.current?.contains(e.target as Node)) closeRef.current();
    }
    document.addEventListener("pointerdown", down);
    return () => document.removeEventListener("pointerdown", down);
  }, [open, root]);
}

// ---------- dropdown (listbox) ----------

export type SelectOption = { value: string; label: string; hint?: string; icon?: string; dot?: string; group?: string };

export function Select(props: {
  id?: string;
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  placeholder?: string;
  label?: string;
  className?: string;
  size?: "sm" | "md";
  align?: "start" | "end";
  disabled?: boolean;
  prefix?: ReactNode;
}) {
  const auto = useId();
  const id = props.id ?? auto;
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const current = props.options.find((o) => o.value === props.value);
  const typed = useRef({ text: "", at: 0 });

  useDismiss(open, root, () => setOpen(false));

  function show() {
    if (props.disabled) return;
    setActive(Math.max(0, props.options.findIndex((o) => o.value === props.value)));
    setOpen(true);
  }
  useEffect(() => {
    if (!open) return;
    list.current?.focus();
  }, [open]);
  useEffect(() => {
    if (!open) return;
    list.current?.querySelector<HTMLElement>(`[data-i="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  function pick(i: number) {
    const o = props.options[i];
    if (o) props.onChange(o.value);
    setOpen(false);
    button.current?.focus();
  }

  function onListKey(e: React.KeyboardEvent) {
    const n = props.options.length;
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(n - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    else if (e.key === "Home") { e.preventDefault(); setActive(0); }
    else if (e.key === "End") { e.preventDefault(); setActive(n - 1); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(active); }
    else if (e.key === "Escape") { e.preventDefault(); setOpen(false); button.current?.focus(); }
    else if (e.key === "Tab") setOpen(false);
    else if (e.key.length === 1) {
      const now = Date.now();
      typed.current = { text: (now - typed.current.at < 700 ? typed.current.text : "") + e.key.toLowerCase(), at: now };
      const i = props.options.findIndex((o) => o.label.toLowerCase().startsWith(typed.current.text));
      if (i >= 0) setActive(i);
    }
  }

  let lastGroup: string | undefined;
  return (
    <div className={`select ${props.size === "sm" ? "sm" : ""} ${props.className ?? ""}`} ref={root}>
      <button
        ref={button}
        id={id}
        type="button"
        className={`select-trigger${open ? " open" : ""}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        aria-label={props.label ? `${props.label}: ${current?.label ?? props.placeholder ?? ""}` : undefined}
        disabled={props.disabled}
        onClick={() => (open ? setOpen(false) : show())}
        onKeyDown={(e) => { if (["ArrowDown", "ArrowUp"].includes(e.key)) { e.preventDefault(); show(); } }}
      >
        {props.prefix}
        {current?.dot && <span className="dot" style={{ background: current.dot }} />}
        {current?.icon && <Icon name={current.icon} />}
        <span className={`select-value${current ? "" : " placeholder"}`}>{current?.label ?? props.placeholder ?? "Choose…"}</span>
        <Icon name="chevron" size={14} className="select-chevron" />
      </button>
      {open && (
        <ul
          ref={list}
          id={`${id}-list`}
          role="listbox"
          tabIndex={-1}
          className={`popover listbox${props.align === "end" ? " end" : ""}`}
          aria-activedescendant={`${id}-opt-${active}`}
          aria-labelledby={id}
          onKeyDown={onListKey}
        >
          {props.options.map((o, i) => {
            const header = o.group && o.group !== lastGroup ? o.group : null;
            lastGroup = o.group;
            return (
              <li key={`${o.value}-${i}`} role="presentation">
                {header && <div className="popover-label">{header}</div>}
                <div
                  id={`${id}-opt-${i}`}
                  data-i={i}
                  role="option"
                  aria-selected={o.value === props.value}
                  className={`option${i === active ? " active" : ""}${o.value === props.value ? " selected" : ""}`}
                  onPointerEnter={() => setActive(i)}
                  onClick={() => pick(i)}
                >
                  {o.dot && <span className="dot" style={{ background: o.dot }} />}
                  {o.icon && <Icon name={o.icon} />}
                  <span className="option-text">
                    <span className="option-label">{o.label}</span>
                    {o.hint && <span className="option-hint">{o.hint}</span>}
                  </span>
                  {o.value === props.value && <Icon name="check" size={15} className="option-check" />}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

// ---------- action menu ----------

export type MenuItem =
  | { label: string; icon?: string; shortcut?: string; danger?: boolean; disabled?: boolean; onSelect: () => void }
  | "divider";

export function Menu(props: { label: string; items: MenuItem[]; trigger?: ReactNode; className?: string; align?: "start" | "end" }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const root = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const actions = props.items.flatMap((it, i) => (it !== "divider" && !it.disabled ? [i] : []));

  useDismiss(open, root, () => setOpen(false));
  useEffect(() => {
    if (open) menu.current?.focus();
  }, [open]);

  function run(i: number) {
    const it = props.items[i];
    setOpen(false);
    button.current?.focus();
    if (it && it !== "divider" && !it.disabled) it.onSelect();
  }

  function onKey(e: React.KeyboardEvent) {
    const at = actions.indexOf(active);
    if (e.key === "ArrowDown") { e.preventDefault(); setActive(actions[Math.min(actions.length - 1, at + 1)]); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive(actions[Math.max(0, at - 1)]); }
    else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); run(active); }
    else if (e.key === "Escape") { e.preventDefault(); setOpen(false); button.current?.focus(); }
    else if (e.key === "Tab") setOpen(false);
  }

  return (
    <div className={`menu ${props.className ?? ""}`} ref={root}>
      <button
        ref={button}
        type="button"
        className={`btn${props.trigger ? "" : " icon-only"}${open ? " pressed" : ""}`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={`${id}-menu`}
        aria-label={props.label}
        title={props.label}
        onClick={() => { setActive(actions[0] ?? -1); setOpen(!open); }}
      >
        {props.trigger ?? <Icon name="more" />}
      </button>
      {open && (
        <div
          ref={menu}
          id={`${id}-menu`}
          role="menu"
          tabIndex={-1}
          className={`popover menu-list${props.align === "start" ? "" : " end"}`}
          aria-activedescendant={active >= 0 ? `${id}-item-${active}` : undefined}
          onKeyDown={onKey}
        >
          {props.items.map((it, i) =>
            it === "divider" ? (
              <div key={i} className="popover-divider" role="separator" />
            ) : (
              <div
                key={i}
                id={`${id}-item-${i}`}
                role="menuitem"
                aria-disabled={it.disabled || undefined}
                className={`option${i === active ? " active" : ""}${it.danger ? " danger" : ""}${it.disabled ? " disabled" : ""}`}
                onPointerEnter={() => !it.disabled && setActive(i)}
                onClick={() => run(i)}
              >
                {it.icon && <Icon name={it.icon} />}
                <span className="option-label grow-text">{it.label}</span>
                {it.shortcut && <kbd>{it.shortcut}</kbd>}
              </div>
            ),
          )}
        </div>
      )}
    </div>
  );
}

// ---------- switch ----------

export function Switch(props: { id?: string; checked: boolean; onChange: (v: boolean) => void; label: ReactNode; hint?: string; disabled?: boolean }) {
  const auto = useId();
  const id = props.id ?? auto;
  return (
    <div className={`switch-row${props.disabled ? " disabled" : ""}`}>
      <button
        id={id}
        type="button"
        role="switch"
        aria-checked={props.checked}
        className="switch"
        disabled={props.disabled}
        onClick={() => props.onChange(!props.checked)}
      >
        <span className="switch-thumb" />
      </button>
      <label htmlFor={id} className="switch-label">
        <span>{props.label}</span>
        {props.hint && <span className="note">{props.hint}</span>}
      </label>
    </div>
  );
}

// ---------- number stepper ----------

export function NumberField(props: { id: string; value: number | ""; onChange: (v: number | "") => void; min?: number }) {
  const min = props.min ?? 0;
  const n = props.value === "" ? min : props.value;
  return (
    <div className="stepper">
      <button type="button" className="stepper-btn" aria-label="Decrease" onClick={() => props.onChange(Math.max(min, n - 1))} disabled={n <= min}>
        <Icon name="minus" size={14} />
      </button>
      <input
        id={props.id}
        type="number"
        inputMode="numeric"
        min={min}
        value={props.value === "" ? "" : String(props.value)}
        onChange={(e) => props.onChange(e.target.value === "" ? "" : Number(e.target.value))}
      />
      <button type="button" className="stepper-btn" aria-label="Increase" onClick={() => props.onChange(n + 1)}>
        <Icon name="plus" size={14} />
      </button>
    </div>
  );
}

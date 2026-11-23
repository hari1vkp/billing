import {
  Children, isValidElement, useId, useLayoutEffect, useRef, useState,
  type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode,
} from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown } from 'lucide-react';
import './Select.css';

type SelectChange = { target: HTMLInputElement; currentTarget: HTMLInputElement };
type SelectProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'type' | 'value' | 'defaultValue' | 'onChange'> & {
  value?: string | number;
  defaultValue?: string | number;
  onChange?: (event: SelectChange) => void;
  placeholder?: string;
  required?: boolean;
};

type OptionProps = { value?: string | number; disabled?: boolean; hidden?: boolean; children?: ReactNode };
type Popup = { left: number; width: number; top?: number; bottom?: number; maxHeight: number };
const menuGap = 8;
const maxMenuHeight = 260;

function collectOptions(children: ReactNode) {
  return Children.toArray(children).flatMap((node) => {
    if (!isValidElement<OptionProps>(node) || node.type !== 'option') return [];
    const label = Children.toArray(node.props.children).join('');
    return [{ ...node.props, label, value: String(node.props.value ?? label) }];
  });
}

export function Select({
  id, value: controlled, defaultValue, onChange, children, placeholder, required, disabled,
  name, form, className = '', onBlur, onClick, onKeyDown, 'aria-describedby': describedBy, ...rest
}: SelectProps) {
  const generatedId = useId();
  const triggerId = id ?? generatedId;
  const menuId = `${triggerId}-options`;
  const errorId = `${triggerId}-error`;
  const options = collectOptions(children);
  const empty = options.find((option) => option.value === '');
  const [uncontrolled, setUncontrolled] = useState(() => String(defaultValue ?? options[0]?.value ?? ''));
  const value = controlled === undefined ? uncontrolled : String(controlled);
  const selected = options.find((option) => option.value === value && value !== '');
  const clearable = !required && Boolean(value) && (Boolean(empty && !empty.disabled) || placeholder !== undefined);
  const items = options.filter((option) => option.value !== '' && !option.hidden);
  if (clearable) items.push({ value: '', label: 'Clear selection' });

  const [open, setOpen] = useState(false);
  const [activeValue, setActiveValue] = useState<string | null>(null);
  const [invalid, setInvalid] = useState(false);
  const [popup, setPopup] = useState<Popup>();
  const trigger = useRef<HTMLButtonElement>(null);
  const proxy = useRef<HTMLInputElement>(null);
  const menu = useRef<HTMLUListElement>(null);
  const typeahead = useRef({ text: '', time: 0 });
  const expanded = open && !disabled;
  const optionId = (index: number) => `${menuId}-${index}`;
  const active = items.findIndex((item) => item.value === activeValue && !item.disabled);
  const validationError = Boolean(invalid && required && !value && !disabled);
  const host = trigger.current?.closest('[role="dialog"]') ?? document.body;

  useLayoutEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  useLayoutEffect(() => {
    if (!expanded) return;
    const button = trigger.current!;
    const panel = menu.current!;
    function position() {
      const bounds = button.getBoundingClientRect();
      const viewport = window.visualViewport;
      const viewportTop = viewport?.offsetTop ?? 0;
      const viewportBottom = viewportTop + (viewport?.height ?? document.documentElement.clientHeight);
      const below = viewportBottom - bounds.bottom - 2 * menuGap;
      const above = bounds.top - viewportTop - 2 * menuGap;
      const desired = Math.min(maxMenuHeight, panel.scrollHeight + 2);
      const placeAbove = below < desired && above > below;
      setPopup({
        left: bounds.left,
        width: bounds.width,
        ...(placeAbove ? { bottom: document.documentElement.clientHeight - bounds.top + menuGap }
          : { top: bounds.bottom + menuGap }),
        maxHeight: Math.min(maxMenuHeight, Math.max(0, placeAbove ? above : below)),
      });
    }

    function dismiss(event: PointerEvent) {
      if (event.target instanceof Node && !button.contains(event.target) && !panel.contains(event.target)) {
        setOpen(false);
      }
    }
    function reposition(event: Event) {
      if (event.target instanceof Node && panel.contains(event.target)) return;
      position();
    }

    // Where available, the browser's top layer also escapes animated dialog clipping.
    if (typeof panel.showPopover === 'function') {
      panel.setAttribute('popover', 'manual');
      panel.showPopover();
    }
    position();
    document.addEventListener('pointerdown', dismiss);
    window.addEventListener('scroll', reposition, true);
    window.addEventListener('resize', reposition);
    window.visualViewport?.addEventListener('scroll', position);
    window.visualViewport?.addEventListener('resize', position);
    const observer = new ResizeObserver(position);
    observer.observe(button);
    return () => {
      observer.disconnect();
      document.removeEventListener('pointerdown', dismiss);
      window.removeEventListener('scroll', reposition, true);
      window.removeEventListener('resize', reposition);
      window.visualViewport?.removeEventListener('scroll', position);
      window.visualViewport?.removeEventListener('resize', position);
      if (typeof panel.hidePopover === 'function' && panel.matches(':popover-open')) panel.hidePopover();
    };
  }, [expanded, items.length]);

  useLayoutEffect(() => {
    const panel = menu.current;
    const item = active >= 0 ? document.getElementById(optionId(active)) : null;
    if (!expanded || !panel || !item) return;
    const bounds = item.getBoundingClientRect();
    const viewport = panel.getBoundingClientRect();
    if (bounds.bottom > viewport.bottom) panel.scrollTop += bounds.bottom - viewport.bottom;
    if (bounds.top < viewport.top) panel.scrollTop -= viewport.top - bounds.top;
  }, [active, expanded, menuId, popup]);

  function show(fromEnd = false) {
    const selected = items.find((item) => item.value === value && value !== '' && !item.disabled);
    const defaultItem = (fromEnd ? [...items].reverse() : items).find((item) => !item.disabled);
    setActiveValue((selected ?? defaultItem)?.value ?? null);
    setOpen(true);
  }

  function choose(index: number) {
    const item = items[index];
    if (!item || item.disabled) return;
    if (item.value !== value) {
      const input = proxy.current!;
      input.value = item.value;
      if (controlled === undefined) setUncontrolled(item.value);
      onChange?.({ target: input, currentTarget: input });
    }
    setInvalid(false);
    setOpen(false);
  }

  function handleKey(event: KeyboardEvent<HTMLButtonElement>) {
    onKeyDown?.(event);
    if (event.defaultPrevented) return;
    const { key } = event;

    if (key === 'ArrowDown' || key === 'ArrowUp' || key === 'Home' || key === 'End') {
      event.preventDefault();
      if (!expanded && key.startsWith('Arrow')) {
        show(key === 'ArrowUp');
        return;
      }
      const backward = key === 'ArrowUp' || key === 'End';
      const direction = backward ? -1 : 1;
      const first = key === 'Home' || (active === -1 && !backward) ? 0
        : key === 'End' || active === -1 ? items.length - 1 : active + direction;
      for (let index = first; index >= 0 && index < items.length; index += direction) {
        if (!items[index].disabled) {
          setActiveValue(items[index].value);
          break;
        }
      }
      setOpen(true);
    } else if (key === 'Enter' || key === ' ') {
      event.preventDefault();
      if (!expanded) show();
      else choose(active);
    } else if (key === 'Escape' && expanded) {
      event.preventDefault();
      event.stopPropagation();
      setOpen(false);
    } else if (key === 'Tab' && expanded) {
      choose(active);
      setOpen(false);
    } else if (key.length === 1 && !event.altKey && !event.ctrlKey && !event.metaKey) {
      const now = performance.now();
      const letter = key.toLowerCase();
      const previous = now - typeahead.current.time < 700 ? typeahead.current.text : '';
      const prefix = previous === letter ? letter : previous + letter;
      typeahead.current = { text: prefix, time: now };
      const start = prefix.length === 1 ? active + 1 : 0;
      for (let offset = 0; offset < items.length; offset += 1) {
        const item = items[(start + offset) % items.length];
        if (item.value && !item.disabled && item.label.toLowerCase().startsWith(prefix)) {
          event.preventDefault();
          setActiveValue(item.value);
          setOpen(true);
          break;
        }
      }
    }
  }

  return (
    <>
      <button {...rest} ref={trigger} id={triggerId} type="button" role="combobox" disabled={disabled}
        form={form} className={`select ds-select-trigger ${className}`}
        aria-expanded={expanded} aria-controls={expanded ? menuId : undefined}
        aria-required={required || undefined}
        aria-invalid={validationError || rest['aria-invalid']}
        aria-describedby={[describedBy, validationError && errorId].filter(Boolean).join(' ') || undefined}
        aria-activedescendant={expanded && active >= 0 ? optionId(active) : undefined}
        onClick={(event) => {
          onClick?.(event);
          if (!event.defaultPrevented) {
            if (expanded) setOpen(false);
            else {
              event.currentTarget.focus();
              show();
            }
          }
        }}
        onKeyDown={handleKey}
        onBlur={(event) => { setOpen(false); onBlur?.(event); }}>
        <span className="ds-select-value" data-placeholder={!selected}>
          {selected?.label ?? (value || placeholder || empty?.label || 'Select an option')}
        </span>
        <ChevronDown size={16} aria-hidden="true" />
      </button>
      <input ref={proxy} type="text" className="ds-select-proxy" aria-hidden="true" tabIndex={-1}
        name={name} form={form} required={required} disabled={disabled} autoComplete="off" value={value}
        onChange={(event) => onChange?.(event)}
        onInvalid={(event) => {
          event.preventDefault();
          setInvalid(true);
          trigger.current?.focus();
        }} />
      {validationError && <span id={errorId} className="ds-select-error" role="alert">Select an option to continue.</span>}
      {expanded && createPortal(
        <ul ref={menu} id={menuId} role="listbox" aria-labelledby={triggerId}
          className="ds-select-menu" style={popup ?? { visibility: 'hidden' }}>
          {items.map((item, index) => (
            <li key={item.value} id={optionId(index)} role="option" aria-selected={item.value !== '' && item.value === value}
              aria-disabled={item.disabled || undefined} data-active={index === active}
              className={item.value === '' ? 'ds-select-option ds-select-option--clear' : 'ds-select-option'}
              onMouseDown={(event) => event.preventDefault()} onClick={() => choose(index)}>
              <span>{item.label}</span>
              {item.value !== '' && item.value === value && <Check size={16} aria-hidden="true" />}
            </li>
          ))}
          {!items.length && <li className="ds-select-empty" role="presentation">No options available</li>}
        </ul>, host,
      )}
    </>
  );
}

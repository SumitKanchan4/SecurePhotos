/**
 * The name box on a "Who is this?" card (T51, owner 2026-11-29). Instead of the plain browser
 * list, it suggests the people already named with their face, under Family, Friends, Relatives,
 * Colleagues and Acquaintances, A to Z within each (people/peopleFormat.ts). Typing narrows the
 * list; ↑ / ↓ and Enter pick a name, Escape closes the list, and a new name is simply typed.
 */
import React, { useEffect, useMemo, useState } from "react";
import type { PersonItem } from "../../types";
import { Face } from "./PeopleOverview";
import { suggestNames } from "./peopleFormat";

interface NameComboboxProps {
  /** Unique per card, for the list's id. */
  id: string;
  /** The line above the box ("58 photos · adds to Rohan"). */
  caption: string;
  /** The box's accessible name. */
  label: string;
  value: string;
  disabled?: boolean;
  people: PersonItem[];
  onChange: (value: string) => void;
}

export const NameCombobox: React.FC<NameComboboxProps> = ({ id, caption, label, value, disabled, people, onChange }) => {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const groups = useMemo(() => suggestNames(people, value), [people, value]);
  const options = useMemo(() => groups.flatMap((g) => g.people), [groups]);
  const typedExisting = people.some((p) => p.name.toLowerCase() === value.trim().toLowerCase());
  const shown = open && !disabled && options.length > 0 && !typedExisting;
  const listId = `${id}-names`;

  useEffect(() => setActive(-1), [value]);

  const pick = (person: PersonItem) => {
    onChange(person.name);
    setOpen(false);
    setActive(-1);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setOpen(true);
      setActive((i) => Math.min(i + 1, options.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter" && shown && active >= 0) {
      e.preventDefault(); // Picks the name instead of saving the card.
      pick(options[active]);
    } else if (e.key === "Escape" && shown) {
      e.stopPropagation();
      setOpen(false);
    }
  };

  return (
    <div className="people-name-field">
      <label className="people-unnamed-label">
        <span>{caption}</span>
        <input
          role="combobox"
          aria-label={label}
          aria-expanded={shown}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={shown && active >= 0 ? `${listId}-${options[active].id}` : undefined}
          autoComplete="off"
          placeholder="Add a name"
          value={value}
          disabled={disabled}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onChange={(e) => {
            onChange(e.target.value);
            setOpen(true);
          }}
          onKeyDown={onKeyDown}
        />
      </label>
      {shown && (
        // Pressing on the list must not take focus from the box (it would close the list first).
        <div className="people-suggest" id={listId} role="listbox" aria-label="People already named" onMouseDown={(e) => e.preventDefault()}>
          {groups.map((group) => (
            <div key={group.title} role="group" aria-label={group.title}>
              <div className="people-suggest-head" aria-hidden="true">
                {group.title}
              </div>
              {group.people.map((person) => {
                const index = options.indexOf(person);
                return (
                  <div
                    key={person.id}
                    id={`${listId}-${person.id}`}
                    role="option"
                    aria-selected={index === active}
                    className={index === active ? "people-suggest-option is-active" : "people-suggest-option"}
                    onMouseEnter={() => setActive(index)}
                    onClick={() => pick(person)}
                  >
                    <Face faceId={person.cover_face_id} name={person.name} size={24} />
                    <span>{person.name}</span>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

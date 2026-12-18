import { type FormEvent, useState } from "react";
import { TextField } from "@/components/text-field";
import { Button } from "@/components/ui/button";
import { m } from "@/lib/paraglide/messages";

export const TITLE_MAX_LENGTH = 200;
export const DESCRIPTION_MAX_LENGTH = 2000;

export type ItemFields = { title: string; description: string };

type Props = {
  initial: ItemFields;
  submitLabel: string;
  pending: boolean;
  onSubmit: (fields: ItemFields) => void;
  // Called when a field changes, so a page can drop what it said about the last attempt.
  onEdit?: () => void;
  children?: React.ReactNode;
};

// The fields of an item, for its creation and its edition: the page decides what a submission
// does and what it tells.
export function ItemForm({ initial, submitLabel, pending, onSubmit, onEdit, children }: Props) {
  const [title, setTitle] = useState(initial.title);
  const [description, setDescription] = useState(initial.description);

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit({ title, description });
  }

  return (
    <form onSubmit={submit} noValidate>
      <TextField
        id="item-title"
        required
        maxLength={TITLE_MAX_LENGTH}
        label={m.items_title_label()}
        value={title}
        onChange={(event) => {
          setTitle(event.target.value);
          onEdit?.();
        }}
      />
      <div className="mt-4 flex flex-col gap-1">
        <label htmlFor="item-description" className="text-sm font-medium">
          {m.items_description_label()}
        </label>
        <textarea
          id="item-description"
          className="min-h-24 rounded-md border border-neutral-300 px-3 py-2"
          maxLength={DESCRIPTION_MAX_LENGTH}
          value={description}
          onChange={(event) => {
            setDescription(event.target.value);
            onEdit?.();
          }}
        />
      </div>
      {children}
      <Button type="submit" className="mt-4" disabled={pending}>
        {submitLabel}
      </Button>
    </form>
  );
}

import type { ComponentProps } from "react";

type Props = ComponentProps<"input"> & { label: string };

// A labelled input; the label is a message the page gives.
export function TextField({ label, id, ...input }: Props) {
  return (
    <div className="mt-4 flex flex-col gap-1">
      <label htmlFor={id} className="text-sm font-medium">
        {label}
      </label>
      <input id={id} className="h-9 rounded-md border border-neutral-300 px-3" {...input} />
    </div>
  );
}

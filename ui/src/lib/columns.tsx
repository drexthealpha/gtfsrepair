import type { ColumnDef } from "@tanstack/react-table";

import { num } from "@/lib/api";

const show = (value: unknown) => (typeof value === "number" ? num(value) : String(value ?? ""));

/** A text column. */
export function text<T>(key: keyof T & string, header: string, className?: string): ColumnDef<T, unknown> {
  return { accessorKey: key, header, cell: (info) => show(info.getValue()), meta: { className } };
}

/** A number column: right aligned; a value that is not a number is shown as it is. */
export function count<T>(key: keyof T & string, header: string): ColumnDef<T, unknown> {
  return { accessorKey: key, header, cell: (info) => show(info.getValue()), meta: { number: true } };
}

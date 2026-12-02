import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type Row,
  type SortingState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import * as React from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";

declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData, TValue> {
    /** A number column: right aligned, tabular figures. */
    number?: boolean;
    className?: string;
  }
}

const EMPTY: never[] = [];

type Props<T> = {
  id?: string;
  columns: ColumnDef<T, unknown>[];
  data: T[] | null;
  /** Rows per page; without it every row is shown. */
  pageSize?: number;
  /** Shows a search box over every column. */
  search?: string;
  rowClassName?: string;
  onRowClick?: (row: T) => void;
  label?: string;
};

export function DataTable<T>({ id, columns, data, pageSize, search, rowClassName, onRowClick, label }: Props<T>) {
  const [sorting, setSorting] = React.useState<SortingState>([]);
  const [filter, setFilter] = React.useState("");
  // This project does not use the React Compiler, so the table instance needs no memoizing.
  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable({
    data: data ?? EMPTY,
    columns,
    state: { sorting, globalFilter: filter },
    onSortingChange: setSorting,
    onGlobalFilterChange: setFilter,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    ...(pageSize ? { getPaginationRowModel: getPaginationRowModel(), initialState: { pagination: { pageSize, pageIndex: 0 } } } : {}),
    autoResetPageIndex: false,
  });
  if (data === null) return <TableSkeleton columns={columns.length} />;
  const open = (row: Row<T>) => onRowClick?.(row.original);
  return (
    <div className="grid grid-cols-1 gap-2">
      {search && data.length > 5 && (
        <Input
          className="max-w-xs"
          placeholder={search}
          aria-label={search}
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
      )}
      <div className="rounded-md border">
        <Table id={id} aria-label={label}>
          <TableHeader>
            {table.getHeaderGroups().map((group) => (
              <TableRow key={group.id}>
                {group.headers.map((header) => {
                  const meta = header.column.columnDef.meta;
                  const sorted = header.column.getIsSorted();
                  const title = flexRender(header.column.columnDef.header, header.getContext());
                  return (
                    <TableHead
                      key={header.id}
                      className={cn(meta?.number && "text-right", meta?.className)}
                      aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined}
                    >
                      {header.column.getCanSort() && header.column.columnDef.header ? (
                        <button
                          type="button"
                          className={cn(
                            "hover:text-foreground inline-flex items-center gap-1",
                            meta?.number && "flex-row-reverse",
                          )}
                          onClick={header.column.getToggleSortingHandler()}
                        >
                          {title}
                          {sorted === "asc" ? (
                            <ArrowUp aria-hidden className="size-3.5" />
                          ) : sorted === "desc" ? (
                            <ArrowDown aria-hidden className="size-3.5" />
                          ) : (
                            <ArrowUpDown aria-hidden className="size-3.5 opacity-40" />
                          )}
                        </button>
                      ) : (
                        title
                      )}
                    </TableHead>
                  );
                })}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {table.getRowModel().rows.length ? (
              table.getRowModel().rows.map((row) => (
                <TableRow
                  key={row.id}
                  className={cn(rowClassName, onRowClick && "cursor-pointer")}
                  onClick={onRowClick ? () => open(row) : undefined}
                >
                  {row.getVisibleCells().map((cell) => {
                    const meta = cell.column.columnDef.meta;
                    return (
                      <TableCell
                        key={cell.id}
                        className={cn(meta?.number && "text-right tabular-nums", meta?.className)}
                      >
                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                      </TableCell>
                    );
                  })}
                </TableRow>
              ))
            ) : (
              <TableRow>
                <TableCell colSpan={columns.length} className="text-muted-foreground h-16 text-center">
                  No rows
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      {pageSize && table.getPageCount() > 1 && (
        <div className="flex items-center justify-end gap-2 text-sm">
          <span className="text-muted-foreground tabular-nums">
            {table.getState().pagination.pageIndex + 1} / {table.getPageCount()}
          </span>
          <Button variant="outline" size="sm" onClick={() => table.previousPage()} disabled={!table.getCanPreviousPage()}>
            Previous
          </Button>
          <Button variant="outline" size="sm" onClick={() => table.nextPage()} disabled={!table.getCanNextPage()}>
            Next
          </Button>
        </div>
      )}
    </div>
  );
}

export function TableSkeleton({ columns = 4, rows = 4 }: { columns?: number; rows?: number }) {
  return (
    <div className="grid grid-cols-1 gap-2 rounded-md border p-3" aria-hidden>
      {Array.from({ length: rows }, (_, row) => (
        <div key={row} className="flex gap-3">
          {Array.from({ length: Math.min(columns, 6) }, (_, cell) => (
            <Skeleton key={cell} className="h-5 flex-1" />
          ))}
        </div>
      ))}
    </div>
  );
}

/** Stops a click on a link or button inside a row from opening the row. */
export const stop = (event: React.MouseEvent) => event.stopPropagation();

"use client";

import type { Key, ReactNode } from "react";

export interface SortDescriptor {
  column: Key;
  direction: "ascending" | "descending";
}

export interface TableColumn<T> {
  id: string;
  header: string;
  isRowHeader?: boolean;
  allowsSorting?: boolean;
  render: (row: T) => ReactNode;
}

export interface TableProps<T> {
  /** Accessible name for the table (also use a visible caption/heading nearby). */
  label: string;
  columns: TableColumn<T>[];
  rows: T[];
  rowKey: (row: T) => Key;
  sortDescriptor?: SortDescriptor;
  onSortChange?: (d: SortDescriptor) => void;
  emptyText?: string;
}

/**
 * A native <table>: th scope, aria-sort on the sorted column, and every link, button or field inside a cell is reached with the Tab key
 * like anywhere else on the page (the earlier grid version moved between cells with the arrow keys and left controls in cells out of
 * the Tab order, PROJECT_PLAN P3-24). Sortable headers are real buttons. Paginate instead of infinite scroll (PROJECT_PLAN 2.4).
 */
export function Table<T extends object>({ label, columns, rows, rowKey, emptyText = "No results.", sortDescriptor, onSortChange }: TableProps<T>) {
  return (
    // Wide tables scroll inside their own region (SC 1.4.10 exception for data tables) instead of scrolling the whole page. `relative` makes
    // it the containing block for visually-hidden (absolutely positioned) text inside cells, which would otherwise escape the scroller and
    // widen the page. The region is focusable so keyboard users can scroll it.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- scrollable regions MUST be focusable so keyboard users can scroll (axe: scrollable-region-focusable)
    <div role="region" aria-label={`${label} (scrollable)`} tabIndex={0} className="relative max-w-full overflow-x-auto border-y-2 border-fg bg-bg">
      <table aria-label={label} className="w-full min-w-[34rem] border-collapse text-left">
        <thead>
          <tr>
            {columns.map((c) => {
              const dir = sortDescriptor?.column === c.id ? sortDescriptor.direction : undefined;
              return (
                <th
                  key={c.id}
                  scope="col"
                  aria-sort={c.allowsSorting ? (dir ?? "none") : undefined}
                  className="min-h-11 border-b-2 border-fg bg-bg-subtle px-4 py-3 font-mono text-xs font-bold uppercase tracking-wider text-fg-muted"
                >
                  {c.allowsSorting && onSortChange ? (
                    <button
                      type="button"
                      className="inline-flex min-h-6 items-center gap-1 font-[inherit] uppercase tracking-[inherit]"
                      onClick={() => onSortChange({ column: c.id, direction: dir === "ascending" ? "descending" : "ascending" })}
                    >
                      {c.header}
                      <span aria-hidden="true">{dir === "ascending" ? "▲" : dir === "descending" ? "▼" : "↕"}</span>
                    </button>
                  ) : (
                    c.header
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 ? (
            <tr>
              <td colSpan={columns.length} className="p-4 text-fg-muted">{emptyText}</td>
            </tr>
          ) : (
            rows.map((r) => (
              <tr key={rowKey(r)} className="border-b border-border-subtle last:border-b-0 hover:bg-bg-subtle">
                {columns.map((c) =>
                  c.isRowHeader ? (
                    <th key={c.id} scope="row" className="px-4 py-3 text-left font-normal [overflow-wrap:anywhere]">{c.render(r)}</th>
                  ) : (
                    <td key={c.id} className="px-4 py-3 [overflow-wrap:anywhere]">{c.render(r)}</td>
                  ),
                )}
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}

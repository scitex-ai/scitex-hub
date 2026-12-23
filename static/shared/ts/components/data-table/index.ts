/**
 * The Hub's table: every cell exactly as the file says, shown as text.
 * scitex-hub consumers should import from "@/components/data-table".
 */

export { DataTableManager } from "./DataTableManager";
export { TableData } from "./_TableData";
export { TableRendering } from "./_TableRendering";
export { TableSelection } from "./_TableSelection";
export { TableEditing } from "./_TableEditing";
export { TableClipboard } from "./_TableClipboard";
export { TableFillHandle } from "./_TableFillHandle";
export { TableColumnRow } from "./_TableColumnRow";

export type {
  Dataset,
  DataRow,
  CellPosition,
  SelectionState,
  DataTableConfig,
} from "./types";

export { TABLE_CONSTANTS } from "./types";

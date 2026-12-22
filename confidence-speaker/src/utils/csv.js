/**
 * Rows to CSV text.
 *
 * Text starting with = + - @ is prefixed: a student can choose their display
 * name, and a spreadsheet would run it as a formula on the coordinator's PC.
 */
export function toCsv(rows) {
  return rows
    .map((row) =>
      row
        .map((cell) => {
          if (typeof cell === "number") return String(cell);
          let text = String(cell ?? "");
          if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
          return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
        })
        .join(",")
    )
    .join("\r\n");
}

export function downloadFile(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

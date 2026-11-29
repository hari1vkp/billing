export function DisplayQr({ rows, label }: {rows: string[]; label: string}) {
  const size = rows.length + 8;
  const modules = rows.flatMap((row, y) => [...row].flatMap((module, x) =>
    module === '1' ? [`M${x + 4} ${y + 4}h1v1h-1z`] : [],
  )).join('');
  return <svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges">
    <rect width={size} height={size} fill="#fff" />
    <path d={modules} fill="#000" />
  </svg>;
}

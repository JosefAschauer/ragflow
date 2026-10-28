// A stored domain the server no longer lists stays selectable, so an
// unchanged save resends it.
export function symbolDomainOptions(symbolMaps: string[], stored?: string) {
  const names =
    stored && !symbolMaps.includes(stored)
      ? [...symbolMaps, stored]
      : symbolMaps;
  return [
    { label: 'None', value: '' },
    ...names.map((m) => ({ label: m, value: m })),
  ];
}

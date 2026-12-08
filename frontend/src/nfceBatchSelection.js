export function selectedEstablishments(keys) {
  return [...new Set(keys.map(key => key.slice(6, 20)))];
}

export function batchSelection(mode, keys, establishment, search) {
  if (mode === 'all_pending') return {mode, q: search || ''};
  return {mode: 'keys', keys: [...new Set(keys.filter(key => key.slice(6, 20) === establishment))].sort()};
}

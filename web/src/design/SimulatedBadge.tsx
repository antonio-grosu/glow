import { Badge } from './Badge';

/** The one "simulat" label, next to every simulated value (CLAUDE.md §4.5). */
export function SimulatedBadge() {
  return <Badge tone="warning">Simulat</Badge>;
}

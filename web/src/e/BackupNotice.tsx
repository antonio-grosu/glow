import { SimulatedBadge } from '../design/SimulatedBadge';

export function BackupNotice({ simulated = false, reason }: { simulated?: boolean; reason?: string | null }) {
  return <p className="backup-notice" role="status"><strong>înregistrare de rezervă</strong>{simulated && <SimulatedBadge />}{reason && <span>{reason}</span>}</p>;
}

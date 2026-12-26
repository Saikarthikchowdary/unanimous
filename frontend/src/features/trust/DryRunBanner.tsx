/** While dry run is on, every screen says so: assistants only say what they would do. */
import type { BackendStatus } from '../../api/types';
import { useSetDryRunMutation } from '../../api/trustApi';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';

export function DryRunBanner({ status }: { status: BackendStatus | undefined }) {
  const [setDryRun, saving] = useSetDryRunMutation();
  if (!status?.dry_run) return null;
  return (
    <Banner
      tone="ai"
      icon="eye"
      title="Dry run is on."
      action={
        <Button size="small" onClick={() => void setDryRun(false)} loading={saving.isLoading}>
          Turn off
        </Button>
      }
    >
      Assistants say what they would do and change nothing. Results say “Would do”, never “Done”.
    </Banner>
  );
}

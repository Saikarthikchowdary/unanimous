import { Component, type ErrorInfo, type ReactNode } from 'react';
import { StatePanel } from '../components/Panel';
import { Button } from '../components/Button';

/** If a screen crashes, show what to do instead of a blank page. The error is not sent anywhere. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Screen crashed', error.message, info.componentStack);
  }

  override render() {
    if (this.state.failed) {
      return (
        <StatePanel
          role="alert"
          illustration="error"
          title="This screen hit a problem"
          action={
            <Button variant="primary" onClick={() => window.location.reload()}>
              Reload Lumi
            </Button>
          }
        >
          Your data on the backend is safe. Reloading usually fixes it.
        </StatePanel>
      );
    }
    return this.props.children;
  }
}

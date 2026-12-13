import React from 'react';
import { AuthModal } from './components/AuthModal';
import { StudioProvider, useStudioData } from './hooks/useStudioData';
import { StudioLayout } from './layouts/StudioLayout';
import { FileManagerPage } from './pages/FileManagerPage';
import { MonitoringPage } from './pages/MonitoringPage';
import { OverviewPage } from './pages/OverviewPage';
import { RequestsPage } from './pages/RequestsPage';
import { SettingsPage } from './pages/SettingsPage';
import { TimelineEditorPage } from './pages/TimelineEditorPage';
import { TranscriptionDetailPage } from './pages/TranscriptionDetailPage';

const ActivePageRouter: React.FC = () => {
  const { activePage } = useStudioData();

  switch (activePage) {
    case 'overview':
      return <OverviewPage />;
    case 'files':
      return <FileManagerPage />;
    case 'requests':
      return <RequestsPage />;
    case 'detail':
      return <TranscriptionDetailPage />;
    case 'timeline':
      return <TimelineEditorPage />;
    case 'monitoring':
      return <MonitoringPage />;
    case 'settings':
      return <SettingsPage />;
    default:
      return <OverviewPage />;
  }
};

export const App: React.FC = () => {
  return (
    <StudioProvider>
      <StudioLayout>
        <ActivePageRouter />
      </StudioLayout>
      <AuthModal />
    </StudioProvider>
  );
};

export default App;

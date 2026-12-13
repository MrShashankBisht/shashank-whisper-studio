import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { AuthModal } from './components/AuthModal';
import { StudioProvider } from './hooks/useStudioData';
import { StudioLayout } from './layouts/StudioLayout';
import { FileManagerPage } from './pages/FileManagerPage';
import { MonitoringPage } from './pages/MonitoringPage';
import { OverviewPage } from './pages/OverviewPage';
import { RequestsPage } from './pages/RequestsPage';
import { SettingsPage } from './pages/SettingsPage';
import { TimelineEditorPage } from './pages/TimelineEditorPage';
import { TranscriptionDetailPage } from './pages/TranscriptionDetailPage';

export const App: React.FC = () => {
  return (
    <StudioProvider>
      <StudioLayout>
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/files" element={<FileManagerPage />} />
          <Route path="/requests" element={<RequestsPage />} />
          <Route path="/jobs" element={<TranscriptionDetailPage />} />
          <Route path="/jobs/:jobId" element={<TranscriptionDetailPage />} />
          <Route path="/timeline" element={<TimelineEditorPage />} />
          <Route path="/timeline/:jobId" element={<TimelineEditorPage />} />
          <Route path="/monitoring" element={<MonitoringPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </StudioLayout>
      <AuthModal />
    </StudioProvider>
  );
};

export default App;

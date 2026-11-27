import React, { useState, useEffect } from 'react';
import { Sidebar } from './components/Sidebar';
import { DashboardPage } from './pages/DashboardPage';
import { QueryPage, ChatMessage } from './pages/QueryPage';
import { FinalResultPage } from './pages/FinalResultPage';
import { ResponseComparisonPage } from './pages/ResponseComparisonPage';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { ExperimentPage } from './pages/ExperimentPage';
import { ModelConfigPage } from './pages/ModelConfigPage';
import { EvaluationConfigPage } from './pages/EvaluationConfigPage';
import { HumanEvalPage } from './pages/HumanEvalPage';
import { QuestionHistoryPage } from './pages/QuestionHistoryPage';
import { KnowledgeBasePage } from './pages/KnowledgeBasePage';
import { AdminDashboard } from './pages/AdminDashboard';

import { AuthModal } from './components/AuthModal';
import { AuthProvider, useAuth } from './context/AuthContext';
import { apiService } from './services/api';
import {
  ModelConfig,
  PipelineRunResponse,
  AnalyticsData,
  ConversationTurn
} from './types';
import { Menu } from 'lucide-react';

const MainApp: React.FC = () => {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<string>('query');
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const [models, setModels] = useState<ModelConfig[]>([]);
  const [latestResult, setLatestResult] = useState<PipelineRunResponse | null>(null);
  const [analytics, setAnalytics] = useState<AnalyticsData | null>(null);
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [authModalMode, setAuthModalMode] = useState<'login' | 'signup' | 'forgot' | 'reset' | 'admin'>('login');
  const [authResetToken, setAuthResetToken] = useState('');
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>(() => {
    try {
      const saved = localStorage.getItem('multi_llm_chat_messages');
      return saved ? JSON.parse(saved) : [];
    } catch {
      return [];
    }
  });
  const [conversationHistory, setConversationHistory] = useState<ConversationTurn[]>(() => {
    try {
      const saved = localStorage.getItem('multi_llm_context_window');
      return saved ? JSON.parse(saved) : [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem('multi_llm_chat_messages', JSON.stringify(chatMessages.slice(-20)));
    } catch {}
  }, [chatMessages]);

  useEffect(() => {
    // Check if user followed a password reset link: ?mode=reset&token=...
    const urlParams = new URLSearchParams(window.location.search);
    const modeParam = urlParams.get('mode');
    const tokenParam = urlParams.get('token');
    if (modeParam === 'reset' && tokenParam) {
      setAuthModalMode('reset');
      setAuthResetToken(tokenParam);
      setIsAuthModalOpen(true);
      // Clean query params from address bar without reloading
      window.history.replaceState({}, document.title, window.location.pathname);
    }
    loadInitialData();
  }, []);

  const loadInitialData = async () => {
    try {
      const modelsData = await apiService.getModels();
      setModels(modelsData);

      const analyticsData = await apiService.getAnalytics();
      setAnalytics(analyticsData);
    } catch (e) {
      console.warn('Initial backend fetch warning (using standard offline fallbacks):', e);
    }
  };

  const handleExecutionComplete = (result: PipelineRunResponse) => {
    setLatestResult(result);
    setConversationHistory((prev) => {
      const answerSnippet = (result.synthesis?.final_response || '').slice(0, 450);
      const updated: ConversationTurn[] = [
        ...prev,
        { role: 'user' as const, content: result.query_text },
        { role: 'assistant' as const, content: answerSnippet },
      ].slice(-8); // Keep last 8 turns (4 Q&A pairs)
      try {
        localStorage.setItem('multi_llm_context_window', JSON.stringify(updated));
      } catch {}
      return updated;
    });
    apiService.getAnalytics().then(setAnalytics).catch(() => {});
  };

  const handleClearContext = () => {
    setChatMessages([]);
    setConversationHistory([]);
    setLatestResult(null);
    try {
      localStorage.removeItem('multi_llm_context_window');
      localStorage.removeItem('multi_llm_chat_messages');
    } catch {}
  };

  const handleNewChat = () => {
    handleClearContext();
    setActiveTab('query');
  };

  const handleSelectHistoryQuestion = (result: PipelineRunResponse) => {
    setLatestResult(result);
    setActiveTab('result');
  };

  const handleOpenAuth = (mode: 'login' | 'signup' | 'forgot' | 'admin' = 'login') => {
    setAuthModalMode(mode);
    setIsAuthModalOpen(true);
  };

  const sidebarWidthClass = isCollapsed ? 'lg:pl-20' : 'lg:pl-64';

  return (
    <div className="min-h-screen bg-[#0b0f19] text-slate-100 flex flex-col font-sans selection:bg-sky-500 selection:text-white">
      {/* Mobile Backdrop */}
      {isMobileOpen && (
        <div
          className="fixed inset-0 bg-slate-950/80 backdrop-blur-sm z-30 lg:hidden"
          onClick={() => setIsMobileOpen(false)}
        />
      )}

      {/* Modern Fixed Left Sidebar */}
      <Sidebar
        activeTab={activeTab === 'result' ? 'query' : activeTab}
        setActiveTab={setActiveTab}
        onOpenAuth={handleOpenAuth}
        onNewChat={handleNewChat}
        isCollapsed={isCollapsed}
        setIsCollapsed={setIsCollapsed}
        isMobileOpen={isMobileOpen}
        setIsMobileOpen={setIsMobileOpen}
      />

      {/* Main Container Area with dynamic sidebar offset */}
      <div className={`flex-1 flex flex-col transition-all duration-200 ${sidebarWidthClass}`}>
        {/* Mobile Header Top Bar */}
        <div className="lg:hidden flex items-center justify-between px-4 h-14 border-b border-slate-800 bg-slate-950/90 backdrop-blur-md sticky top-0 z-20">
          <button
            onClick={() => setIsMobileOpen(true)}
            className="p-2 text-slate-400 hover:text-white rounded-lg hover:bg-slate-800 transition-colors"
          >
            <Menu className="w-5 h-5" />
          </button>
          <span className="font-bold text-sm text-white">Multi-LLM Synthesis</span>
          <div className="w-6" />
        </div>

        {/* Content Workspace */}
        <main
          className={
            activeTab === 'query'
              ? 'flex-1 w-full max-w-4xl mx-auto px-4 sm:px-6 flex flex-col h-[calc(100vh-3.5rem)] lg:h-screen'
              : 'flex-1 w-full max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8'
          }
        >
          {activeTab === 'dashboard' && (
            <DashboardPage
              analytics={analytics}
              onNavigateToQuery={() => setActiveTab('query')}
              onNavigateToExperiments={() => setActiveTab('experiments')}
            />
          )}

          {activeTab === 'query' && (
            <QueryPage
              availableModels={models}
              messages={chatMessages}
              setMessages={setChatMessages}
              onExecutionComplete={handleExecutionComplete}
              conversationHistory={conversationHistory}
              onClearContext={handleClearContext}
              onViewDetails={(res) => {
                setLatestResult(res);
                setActiveTab('result');
              }}
            />
          )}

          {activeTab === 'history' && (
            <QuestionHistoryPage
              onSelectQuestion={handleSelectHistoryQuestion}
              onNavigateToQuery={() => setActiveTab('query')}
              onOpenAuth={() => handleOpenAuth('login')}
            />
          )}

          {activeTab === 'knowledge-base' && (
            <KnowledgeBasePage />
          )}


          {activeTab === 'result' && latestResult && (
            <FinalResultPage
              result={latestResult}
              onNewQuery={() => setActiveTab('query')}
            />
          )}

          {activeTab === 'comparison' && (
            <ResponseComparisonPage
              result={latestResult}
              onNavigateToQuery={() => setActiveTab('query')}
            />
          )}

          {activeTab === 'analytics' && (
            <AnalyticsPage analytics={analytics} />
          )}

          {activeTab === 'experiments' && (
            <ExperimentPage />
          )}

          {activeTab === 'models' && (
            <ModelConfigPage
              models={models}
              onModelsUpdated={loadInitialData}
            />
          )}

          {activeTab === 'evaluation' && (
            <EvaluationConfigPage />
          )}

          {activeTab === 'human-eval' && (
            <HumanEvalPage />
          )}

          {activeTab === 'admin' && (
            <AdminDashboard />
          )}
        </main>

        {/* Footer */}
        <footer className="border-t border-slate-900 bg-slate-950/40 py-5 text-center text-xs text-slate-400">
          <div className="max-w-6xl mx-auto px-4 flex flex-col sm:flex-row items-center justify-between gap-3">
            <div>
              Multi-LLM Response Evaluation & Adaptive Answer Synthesis &bull; Research Architecture
            </div>
            <div className="flex items-center space-x-3 font-mono text-[11px] text-slate-400">
              <span>OpenRouter Gateway</span>
              <span>&bull;</span>
              <span>RBAC Secured</span>
              <span>&bull;</span>
              <span>Live & Sim Telemetry</span>
            </div>
          </div>
        </footer>
      </div>

      {/* Authentication Modal with Admin Login Support */}
      <AuthModal
        isOpen={isAuthModalOpen}
        onClose={() => {
          setIsAuthModalOpen(false);
          setAuthResetToken('');
        }}
        initialMode={authModalMode}
        initialResetToken={authResetToken}
      />
    </div>
  );
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <MainApp />
    </AuthProvider>
  );
};

export default App;

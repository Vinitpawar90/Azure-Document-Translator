import { useCallback, useEffect, useState } from 'react';
import Header from './components/Header/Header.jsx';
import Sidebar from './components/Sidebar/Sidebar.jsx';
import Footer from './components/Footer/Footer.jsx';
import FeedbackDialog from './components/FeedbackDialog/FeedbackDialog.jsx';
import TranslatePage from './pages/TranslatePage/TranslatePage.jsx';
import HistoryPage from './pages/HistoryPage/HistoryPage.jsx';
import HelpPage from './pages/HelpPage/HelpPage.jsx';
import UsagePage from './pages/UsagePage/UsagePage.jsx';
import useTranslation from './hooks/useTranslation.js';
import useHistory from './hooks/useHistory.js';
import useMonthlyLimit from './hooks/useMonthlyLimit.js';
import useMediaQuery from './hooks/useMediaQuery.js';
import './App.css';

const MOBILE_QUERY = '(max-width: 760px)';
const SIDEBAR_KEY = 'sidebarOpen';

function App() {
  const [activeView, setActiveView] = useState('translate');
  const history = useHistory();
  const monthly = useMonthlyLimit();
  const translation = useTranslation({
    onFinished: () => {
      history.refresh();
      monthly.refresh();
    },
  });

  const isMobile = useMediaQuery(MOBILE_QUERY);
  // Desktop remembers expanded/collapsed; mobile always starts closed
  const [desktopOpen, setDesktopOpen] = useState(() => localStorage.getItem(SIDEBAR_KEY) !== 'false');
  const [mobileOpen, setMobileOpen] = useState(false);
  // Desktop, collapsed: hovering the menu button opens the sidebar until the mouse leaves it
  const [hoverOpen, setHoverOpen] = useState(false);
  const [feedbackOpen, setFeedbackOpen] = useState(false);
  const closeFeedback = useCallback(() => setFeedbackOpen(false), []);
  const sidebarPeek = !isMobile && !desktopOpen && hoverOpen;
  const sidebarOpen = isMobile ? mobileOpen : desktopOpen || sidebarPeek;

  useEffect(() => {
    localStorage.setItem(SIDEBAR_KEY, String(desktopOpen));
  }, [desktopOpen]);

  // Close the mobile drawer when switching to desktop size, and on Escape
  useEffect(() => {
    if (!isMobile) setMobileOpen(false);
  }, [isMobile]);

  useEffect(() => {
    if (!mobileOpen) return undefined;
    const onKey = (e) => e.key === 'Escape' && setMobileOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [mobileOpen]);

  const toggleSidebar = () => {
    setHoverOpen(false); // a click while hovering keeps it open; a click when open closes it
    if (isMobile) setMobileOpen((open) => !open);
    else setDesktopOpen((open) => !open);
  };

  const navigate = (view) => {
    if (view === 'history') history.refresh();
    setActiveView(view);
    setMobileOpen(false);
  };

  const startNewTranslation = () => {
    if (translation.status !== 'loading') translation.reset();
    navigate('translate');
  };

  return (
    <div className="app">
      <Header
        menuOpen={sidebarOpen}
        onMenuToggle={toggleSidebar}
        showMenuToggle={isMobile}
        onHelp={() => navigate('help')}
        helpActive={activeView === 'help'}
      />

      <div className="app__body">
        <Sidebar
          open={sidebarOpen}
          isMobile={isMobile}
          peek={sidebarPeek}
          onPeek={setHoverOpen}
          onClose={() => setMobileOpen(false)}
          onToggle={toggleSidebar}
          activeView={activeView}
          onNavigate={navigate}
          onNewTranslation={startNewTranslation}
          historyCount={history.allTotal}
          monthlyLimit={monthly.limit}
        />

        <div className="app__content">
          <main className="app__main">
            {activeView === 'translate' && <TranslatePage translation={translation} />}
            {activeView === 'history' && (
              <HistoryPage
                history={history}
                languages={translation.languages}
                onNewTranslation={startNewTranslation}
              />
            )}
            {activeView === 'usage' && <UsagePage languages={translation.languages} />}
            {activeView === 'help' && <HelpPage />}
          </main>

          <Footer onFeedback={() => setFeedbackOpen(true)} />
        </div>
      </div>
      <FeedbackDialog
        open={feedbackOpen}
        page={activeView}
        // the translation on screen: its original and translated files go with the feedback
        translationId={activeView === 'translate' ? translation.result?.id : undefined}
        onClose={closeFeedback}
      />
    </div>
  );
}

export default App;

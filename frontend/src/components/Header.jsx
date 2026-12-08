export default function Header({ activeTab, onTab, onHome }) {
  return (
    <header className="header">
      <button type="button" className="brand" onClick={onHome} aria-label="Weekender home">
        <span className="brand-mark">◈</span>
        <span className="brand-name">WEEKENDER</span>
      </button>
      <nav className="tabs" aria-label="Sections">
        {[['search', 'Explore'], ['subscribe', 'Subscribe']].map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`tab${activeTab === key ? ' active' : ''}`}
            aria-current={activeTab === key ? 'page' : undefined}
            onClick={() => onTab(key)}
          >
            {label}
          </button>
        ))}
      </nav>
      <div className="header-spacer" />
    </header>
  );
}

// Weekly email is not built yet; this tab stays a "coming soon" page.
export default function SubscribeTab() {
  return (
    <div className="coming">
      <div className="badge">Coming Soon</div>
      <div className="mark">✉</div>
      <h1>Your weekend,<br />curated weekly</h1>
      <p>Get personalized recommendations for concerts, restaurants, events, and hidden gems delivered every Thursday.</p>
      <p style={{ fontSize: 15, color: 'rgba(255,255,255,0.4)' }}>
        We&apos;re putting the finishing touches on our weekly digest.<br />Check back soon!
      </p>
      <p className="sources-note">Sources: Ticketmaster • Google Places • Parallel • Eater • The Infatuation • Reddit • Atlas Obscura</p>
    </div>
  );
}

import './Footer.css';

function Footer({ onFeedback }) {
  return (
    <footer className="footer">
      <button type="button" className="footer__feedback" onClick={onFeedback}>
        Send feedback
      </button>
    </footer>
  );
}

export default Footer;

import { useCallback, useEffect, useRef, useState } from 'react';

// Horizontally scrolling row (filter chips) with a fade at whichever edge still
// has more content, so a chip cut off at the screen edge reads as "scroll for
// more" instead of looking broken. The fades ignore pointer events.
export default function ScrollFade({ className = '', children, ...rest }) {
  const ref = useRef(null);
  const [edges, setEdges] = useState({ left: false, right: false });

  const update = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const max = el.scrollWidth - el.clientWidth;
    const left = el.scrollLeft > 2;
    const right = max > 2 && el.scrollLeft < max - 2;
    setEdges((e) => (e.left === left && e.right === right ? e : { left, right }));
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    update();
    el.addEventListener('scroll', update, { passive: true });
    let ro;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(update);
      ro.observe(el);
      for (const child of el.children) ro.observe(child);
    }
    window.addEventListener('resize', update);
    return () => {
      el.removeEventListener('scroll', update);
      window.removeEventListener('resize', update);
      if (ro) ro.disconnect();
    };
  }, [update, children]);

  const cls = `scroll-fade${edges.left ? ' fade-left' : ''}${edges.right ? ' fade-right' : ''}`;
  return (
    <div className={cls}>
      <div ref={ref} className={className} {...rest}>
        {children}
      </div>
      <span className="scroll-hint left" aria-hidden="true">‹</span>
      <span className="scroll-hint right" aria-hidden="true">›</span>
    </div>
  );
}

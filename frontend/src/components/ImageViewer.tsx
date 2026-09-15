import { useEffect, useRef, useState } from "react";
import { PageInfo } from "../lib/api";

interface Props {
  src: string;
  page?: PageInfo;
  highlight: number[] | null; // [x, y, w, h] in page pixels
}

/** The processed page with the focused cell outlined. The outline is drawn in
 *  page-pixel coordinates on an SVG that scales with the image, so it stays
 *  put at any zoom. The view scrolls the highlighted cell into sight. */
export default function ImageViewer({ src, page, highlight }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [nat, setNat] = useState<{ w: number; h: number } | null>(
    page ? { w: page.width, h: page.height } : null,
  );

  useEffect(() => {
    if (page) setNat({ w: page.width, h: page.height });
  }, [page]);

  useEffect(() => {
    if (!highlight || !box.current || !nat) return;
    const el = box.current;
    const scale = el.clientWidth / nat.w;
    const [, y, , h] = highlight;
    const target = y * scale - el.clientHeight / 2 + (h * scale) / 2;
    el.scrollTo({ top: Math.max(0, target), behavior: "smooth" });
  }, [highlight, nat]);

  return (
    <div ref={box} className="relative overflow-auto max-h-[75vh] rounded-md bg-ink-50">
      <div className="relative">
        <img src={src} alt="page" className="w-full block"
             onLoad={(e) => !nat && setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })} />
        {nat && highlight && highlight[2] > 0 && (
          <svg className="absolute inset-0 w-full h-full pointer-events-none"
               viewBox={`0 0 ${nat.w} ${nat.h}`} preserveAspectRatio="none">
            <rect x={highlight[0]} y={highlight[1]} width={highlight[2]} height={highlight[3]}
                  fill="rgba(59,86,128,0.12)" stroke="#1F3A5F" strokeWidth={Math.max(2, nat.w / 500)} />
          </svg>
        )}
      </div>
    </div>
  );
}

import { continueRender, delayRender, staticFile } from "remotion";

interface LocalFontSpec {
  family: string;
  file: string;
  weight: string;
  style: "normal" | "italic";
}

const LOCAL_FONTS: LocalFontSpec[] = [
  { family: "Cormorant Garamond", file: "fonts/CormorantGaramond-Regular.ttf", weight: "400", style: "normal" },
  { family: "Cormorant Garamond", file: "fonts/CormorantGaramond-SemiBold.ttf", weight: "600", style: "normal" },
  { family: "Cormorant Garamond", file: "fonts/CormorantGaramond-Italic.ttf", weight: "400", style: "italic" },
  { family: "Playfair Display", file: "fonts/PlayfairDisplay-Regular.ttf", weight: "400", style: "normal" },
  { family: "Playfair Display", file: "fonts/PlayfairDisplay-SemiBold.ttf", weight: "600", style: "normal" },
  { family: "Playfair Display", file: "fonts/PlayfairDisplay-Italic.ttf", weight: "400", style: "italic" },
  { family: "Be Vietnam Pro", file: "fonts/BeVietnamPro-Light.ttf", weight: "300", style: "normal" },
  { family: "Be Vietnam Pro", file: "fonts/BeVietnamPro-Regular.ttf", weight: "400", style: "normal" },
  { family: "Be Vietnam Pro", file: "fonts/BeVietnamPro-Medium.ttf", weight: "500", style: "normal" },
  { family: "Be Vietnam Pro", file: "fonts/BeVietnamPro-SemiBold.ttf", weight: "600", style: "normal" },
  { family: "JetBrains Mono", file: "fonts/JetBrainsMono-Regular.ttf", weight: "400", style: "normal" },
  { family: "JetBrains Mono", file: "fonts/JetBrainsMono-Medium.ttf", weight: "500", style: "normal" },
  { family: "JetBrains Mono", file: "fonts/JetBrainsMono-SemiBold.ttf", weight: "600", style: "normal" },
  { family: "JetBrains Mono", file: "fonts/JetBrainsMono-Italic.ttf", weight: "400", style: "italic" },
];

let fontsLoadedPromise: Promise<void> | null = null;

export function ensureVietnameseFontsLoaded(): void {
  if (typeof window === "undefined" || typeof FontFace === "undefined") {
    return;
  }

  if (!fontsLoadedPromise) {
    const handle = delayRender("Loading Vietnamese local fonts");
    fontsLoadedPromise = Promise.all(
      LOCAL_FONTS.map(async (spec) => {
        const face = new FontFace(spec.family, `url('${staticFile(spec.file)}') format('truetype')`, {
          weight: spec.weight,
          style: spec.style,
        });
        const loaded = await face.load();
        document.fonts.add(loaded);
      })
    )
      .then(() => {
        continueRender(handle);
      })
      .catch((err) => {
        console.error("Failed to load local fonts:", err);
        continueRender(handle);
      });
  }
}

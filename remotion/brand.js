import {loadFont as loadMontserrat} from "@remotion/google-fonts/Montserrat";
import {loadFont as loadLeagueSpartan} from "@remotion/google-fonts/LeagueSpartan";

// These are the exact Beyond Tomorrow Brand Kit colours.
const body = loadMontserrat("normal", {
  weights: ["400", "500", "600", "700"],
  subsets: ["latin"],
});

const display = loadLeagueSpartan("normal", {
  weights: ["600", "700", "800"],
  subsets: ["latin"],
});

export const BRAND = Object.freeze({
  colors: Object.freeze({
    midnightNavy: "#071426",
    deepSpaceBlue: "#101F3C",
    electricBlue: "#2563EB",
    cosmicViolet: "#8B5CF6",
    pureWhite: "#FFFFFF",
  }),
  fonts: Object.freeze({
    body: body.fontFamily,
    display: display.fontFamily,
  }),
});

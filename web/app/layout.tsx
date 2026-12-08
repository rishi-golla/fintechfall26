import "@fontsource-variable/inter/wght.css";
import "@fontsource-variable/manrope/wght.css";
import "./styles.css";
import "./motion.css";
import "@xyflow/react/dist/style.css";
import type { ReactNode } from "react";

export const metadata = {title:"ClaimForge | Revenue recovery", description:"Diagnostic laboratory claims workspace"};

export default function Layout({children}:{children:ReactNode}) {
  return <html lang="en"><body>{children}</body></html>;
}

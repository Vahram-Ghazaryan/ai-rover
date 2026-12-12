import type { Metadata } from "next";
import { MissionControlShell } from "@/components/layout/MissionControlShell";
import "./globals.css";

export const metadata: Metadata = {
  title: "AI Vision Rover Mission Control",
  description: "Real-time telemetry, YOLOv8 perception, and manual/autonomous rover control.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className="dark">
      <body className="bg-slate-950 text-slate-100 antialiased">
        <MissionControlShell>{children}</MissionControlShell>
      </body>
    </html>
  );
}

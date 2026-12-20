import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ATMS Autopilot",
  description: "Control claiming and processing for the ATMS bot",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
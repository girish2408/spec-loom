import RunBoard from "./RunBoard";

// One placeholder page for static export; the board reads the real id from the URL.
export function generateStaticParams() {
  return [{ id: "_" }];
}

export default function Page() {
  return <RunBoard />;
}

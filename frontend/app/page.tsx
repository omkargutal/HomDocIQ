"use client";

import { useCallback, useEffect, useState } from "react";

type Archive = { id: number; name: string; status: string; files: number; error: string | null };
type Doc = { id: string; path: string; type: string | null; confidence: string | null; summary: string | null; status: string; reason: string | null };

export default function Home() {
  const [archives, setArchives] = useState<Archive[]>([]);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [status, setStatus] = useState("");
  const [filename, setFilename] = useState("");
  const [message, setMessage] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, d] = await Promise.all([fetch("/api/archives"), fetch(`/api/documents?status=${status}`)]);
      if (!a.ok || !d.ok) throw new Error();
      setArchives(await a.json());
      setDocs(await d.json());
    } catch {
      setMessage("Cannot reach the API.");
    }
  }, [status]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    const r = await fetch("/api/archives", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename }),
    });
    setMessage(r.ok ? "Added to the queue." : "That ZIP was not found in the archive folder.");
    load();
  }

  return (
    <main>
      <h1>HomDocIQ</h1>
      <form onSubmit={add}>
        <input value={filename} onChange={(e) => setFilename(e.target.value)} placeholder="file.zip" />{" "}
        <button>Process ZIP</button> <a href="/api/report">Download Excel report</a> <span>{message}</span>
      </form>

      <h2>Archives</h2>
      <table>
        <thead><tr><th>Name</th><th>Status</th><th>Files</th><th>Error</th></tr></thead>
        <tbody>
          {archives.map((a) => (
            <tr key={a.id}><td>{a.name}</td><td>{a.status}</td><td>{a.files}</td><td>{a.error}</td></tr>
          ))}
        </tbody>
      </table>

      <h2>Documents (first 100)</h2>
      <select value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">All</option>
        {["classified", "needs_review", "extracted", "duplicate", "skipped", "failed"].map((s) => <option key={s}>{s}</option>)}
      </select>
      <table>
        <thead><tr><th>ID</th><th>Path</th><th>Type</th><th>Confidence</th><th>Summary</th><th>Status</th><th>Reason</th></tr></thead>
        <tbody>
          {docs.map((d) => (
            <tr key={d.id}><td>{d.id}</td><td>{d.path}</td><td>{d.type}</td><td>{d.confidence}</td><td>{d.summary}</td><td>{d.status}</td><td>{d.reason}</td></tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}

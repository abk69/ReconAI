"use client";

import { useEffect, useState } from "react";

import { currentUser } from "@/lib/api/auth";

export function useSignedInRole(): { role: string | null; ready: boolean } {
  const [role, setRole] = useState<string | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    currentUser(controller.signal)
      .then((user) => {
        setRole(user.role);
        setReady(true);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setRole(null);
          setReady(true);
        }
      });
    return () => controller.abort();
  }, []);

  return { role, ready };
}

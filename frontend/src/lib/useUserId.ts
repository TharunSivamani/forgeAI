"use client";

import { useEffect, useState } from "react";

const KEY = "forge.userId";
export const DEFAULT_USER_ID = "local";

/** Only matters when the server has ALLOW_DEV_IDENTITY on. */
export function useUserId(): [string, (value: string) => void] {
  const [userId, setUserId] = useState(DEFAULT_USER_ID);
  useEffect(() => {
    const stored = window.localStorage.getItem(KEY);
    if (stored) setUserId(stored);
  }, []);
  return [
    userId,
    (value: string) => {
      setUserId(value);
      window.localStorage.setItem(KEY, value);
    },
  ];
}

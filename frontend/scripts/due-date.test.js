import assert from "node:assert/strict";
import { test } from "node:test";

import { formatDueDate } from "../modules/loans/dates.ts";

test("a due date is the chosen day in every time zone of the browser", () => {
  for (const timeZone of ["America/New_York", "Pacific/Honolulu", "UTC", "Europe/Berlin", "Pacific/Kiritimati"]) {
    process.env.TZ = timeZone;
    // As the web app sends the day and the server returns it.
    assert.equal(formatDueDate("en-US", "2027-05-01T00:00:00Z"), "May 1, 2027", timeZone);
  }
});

import { expect, it } from "vitest";
import { districtGroups } from "../lib/districts";

it("groups district labels by normalized key and averages only located offers", () => {
  expect(districtGroups([
    { district: "Miraflores", latitude: -12, longitude: -77 },
    { district: "MIRAFLORES", latitude: -14, longitude: -75 },
    { district: "Miraflores", latitude: null, longitude: -77 },
    { district: null, latitude: -11, longitude: -78 },
  ])).toEqual([{ key: "miraflores", district: "Miraflores", count: 2, latitude: -13, longitude: -76 }]);
});

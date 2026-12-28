# Travel closets

Design for [#16](https://github.com/a-pidaparti/uniformity/issues/16).
The first release uses manual packing and one active trip. Multiple plans and
past trips can coexist. The full wardrobe remains the source of truth.

## Planning and packing

Open **Trips → New trip**. Only a name is required. Destination, start and end
dates are optional. If both dates are present, the end cannot precede the start.
Dates never switch closets automatically. Search or filter the full inventory,
select a garment and set how many copies to bring. Show owned and clean counts.
Exclude archived items and pending reviews. A plan can include dirty pieces
that need washing. Planning reserves nothing.

The packing list shows a photo, name and packed/planned counter per garment
plus total progress. Use +/− to pack individual clean copies, check the row to
pack all remaining copies, or uncheck to reset. Removing a row removes only
its trip link. Flag shortages after inventory edits or laundry. Block departure
until packed quantities fit current clean stock. Allow departure with planned
items left behind after confirming the omissions. Require at least one packed
copy. Freeze the list at departure.

## Data and lifecycle

| Record | Fields and constraints |
| --- | --- |
| Trip | ID, name, optional destination and dates, status (planning, active, archived), created and ended timestamps, revision. A partial unique index permits one active trip per wardrobe. |
| Trip item | Primary key (trip ID, item ID), foreign keys to trip and item, planned, packed, packed_dirty. Require 0 ≤ packed_dirty ≤ packed ≤ planned and planned ≥ 1. No copied garments or photos. |
| Closet selection | Per-browser choice of full inventory or the active trip ID. Validate each request and fall back to full when the trip ends. Reject stale trip writes. |

Start with zero packed dirty copies. Activate in one serialized transaction
that rechecks item membership and counts. A planning list may be archived
without activating. **End trip** confirms, archives the list read-only, records
the end time and restores full view. Keep final counts for history. Global
laundry already reflects use, so ending never applies it twice. Retain item
links and show current names/photos, including archived garments. Reusing a
list creates a new plan with packed counts reset.

## Availability during travel

A persistent closet switcher in the header shows **Full wardrobe** and the
active trip. Switching views leaves the trip running.

| Surface | Full wardrobe | Active trip |
| --- | --- | --- |
| Inventory | All active garments with global counts | Packed rows only, including fully dirty ones, with counts for the bag |
| Picker and AI candidates | At least one clean copy globally | At least one clean packed copy |
| Saved outfits | All, with usual availability indicators | Keep all visible, flag unpacked or dirty picks and disable use until eligible |
| Read-only closet query | Entire active inventory | Unchanged, independent of the browser selection |

Use one server-side eligibility query for manual picks, AI candidates, pins
and returned suggestions. Recheck picks before use. Saved outfits always
reference the same garment IDs and survive the end of a trip. Offer the
destination as an editable default for the existing optional weather lookup.
Fetch only on request and send only confirmed conditions and wearing context
to the suggestion service. Do not infer a future forecast from today's weather.

For a garment with total Q, global dirty D, packed P and packed dirty B,
clean copies in the bag equal P − B. Clean copies at home equal
(Q − P) − (D − B). In trip view a laundry action updates B and D together.
In full view show a **Home / Packed** choice for split stacks, including bulk
actions. A home action changes only D, bounded by home stock. Reject any
write that would leave negative stock in either location. Update the garment's
last-dirty time once per successful dirty action in either location. Block
archiving a packed garment and reducing Q below P while active. Reducing Q
removes home clean copies first, then home dirty copies. Use a single write
transaction and revision checks for these changes.

Example with three shirts and two packed copies. After dirtying one on the
trip, one clean shirt remains in the bag and one at home. After dirtying the
second, the trip picker must exclude the shirt even though the home copy is
clean. Ending the trip leaves one clean and two dirty globally.

## Implementation issues

1. **Persist trip plans and transitions.** Add the tables, constraints and
   transactional create, activate and archive operations. Test competing
   activations, invalid counts, archived items and preserved outfit references.
2. **Build the trip editor and packing checklist.** Depends on 1. Support
   selecting, removing, partially packing and checking off copies. Verify
   reload, shortages, omitted rows, empty lists and independent plans.
3. **Add the closet switcher and location-aware laundry.** Depends on 1–2.
   Verify the three-shirt example, bulk actions, quantity edits, stale tabs,
   ending from either view and returning to full inventory without data loss.
4. **Scope outfits and weather to the selected closet.** Depends on 3. Test
   manual picks, stale pins, AI output, saved outfits and opt-in weather.
   Finish with a five-day plan containing three shirts, two pairs of pants
   and shoes. Confirm unpacked items stay out of every trip suggestion.

Generating a list from outfits and suggesting a capsule wardrobe are deferred.
Both would produce editable plans and require explicit packing confirmation.

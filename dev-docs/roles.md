# Roles of the members of an inventory

Every member of an inventory has one of four roles. This page records the rules and the reasons behind them. The code is in `backend/account_auth/roles.py` and `backend/account_auth/role_views.py`, the frontend asks with `frontend/src/hooks/use-can.ts`.

## Roles and actions

The roles are ordered, and each one includes those before it. Code never asks for a role. It asks for an **action**:

| Role | Action | Allows |
| --- | --- | --- |
| Viewer | `read` | Seeing and searching everything, search results as a file, own saved filters. Giving back what is lent to oneself. |
| Borrower | `borrow` | Lending and reserving in one's own name. |
| Editor | `edit` | Creating, changing and moving entries, stock, photos, attachments, tags, labels, the export of the inventory, giving back for others. |
| Admin | `admin` | Categories and fields, members and roles, all settings, import, deleting the inventory. |

Five actions stand for one thing each. An inventory changes with a switch who may do it (`InventoryRoleSettings`):

| Action | Without the switch | Switch | With the switch |
| --- | --- | --- | --- |
| `delete`: entries, also by moving them into another inventory | Admin | `editors_delete` | Editor |
| `take_stock`: pieces out of the stock | Editor | `borrowers_take_stock` | Borrower |
| `history`: of an entry | Editor | `everybody_sees_history` | Viewer |
| `inventory_history`: of the whole inventory | Admin | `everybody_sees_history` | Viewer |
| `publish`: showing something to people without an account | Editor | `only_admins_publish` | Admin |

Some modules have a switch of their own, for example who starts a stocktake.

## Why these rules

- **Four fixed roles.** A person chooses between look, borrow, work and manage. Free rights would be harder to explain and to test. Each switch doubles what has to be tested, so there are few.
- **Existing members became Admin.** That is what they could do before, so nobody loses anything with the update. In the database, Admin is also the default of the column: an older version that runs after a rollback still can add members.
- **Actions instead of roles.** Which role an action needs is in one place, and an inventory can change it.
- **A view without a declaration needs `admin`.** A forgotten declaration closes a function instead of opening it.
- **404 for others, 403 for members.** Whoever isn't a member doesn't learn that an inventory exists. A member whose role isn't enough gets `role_insufficient`, with `role` and `required` in `params`.
- **Giving back needs only `read`.** Otherwise somebody whose role was lowered would be stuck with a loan.
- **Lending needs only `read` for what was accepted.** A member without the right to lend can ask, and the yes of somebody with `edit` (or `admin`, by a switch) is the permission. `LoanAccess.can_lend()` decides that, also whether an Editor may hand it out to the member. Without a request, lending needs `borrow`.
- **Switching off what is public never needs `publish`.** It must always be possible to close something.
- **`publish` is about opening something, not about filling it.** With `only_admins_publish`, an Editor still adds entries to a collection that is public, sets the tags of its rule, or offers an article on a public sales page, and visitors see that.
- **A Borrower who takes pieces can undo it**, but not add any. So the server remembers for an hour what this person took (`StockTaken`).
- **The last Admin stays.** Demoting, removing or leaving is refused with `last_inventory_admin` while there are other members. An account that can't sign in counts as none. It can still happen that no Admin is left, because an account was deleted or single sign-on took the role away. Then an instance administrator names one of the members, without seeing any entry.
- **Instance administrators have no role from that.** What they see of an inventory depends on their membership, as for everybody.

The role counts at the moment of the request. An API key, a token for MCP and an open AI chat have the present role of their owner, never the one from when they were created. For a key, the scope has to allow the request as well, see [api-key-scopes.md](api-key-scopes.md).

## Single sign-on

`OIDC_GROUP_INVENTORIES` maps groups to inventories, `{"<group>": "<inventory uuid>"}`, or with a role: `{"<group>": {"inventory": "<uuid>", "role": "borrower"}}`.

- With a role, it is set at every login, and the highest role of all groups wins. Nobody can change it by hand (`managed_role_forbidden`), because the next login would undo that.
- Without a role, new members become Admin, and later logins leave the role alone.
- Several groups of one inventory either all have a role or none. Otherwise it would be unclear who decides.
- An unknown role stops the start, like an invalid UUID. A default would give somebody more or less than intended.
- A mapping takes effect once a member of the group has signed in, not at the start. With a typo in the name of a group, nobody would be in it, and every login would remove one more member.

## Adding a view

A view that is about an inventory uses `InventoryAccessMixin` and sets `required_action`:

- one name for everything, or
- a mapping from the action of a ViewSet or the HTTP method to a name, with `"*"` for all others, or
- `READ_BORROW`, `READ_EDIT` or `READ_ADMIN`.

```python
class ThingView(StandardOrAPIKeyAuthMixin, InventoryAccessMixin, APIView):
    required_action = READ_EDIT

    def patch(self, request, thing_uuid):
        thing = self.require_role(get_object_or_404(Thing, uuid=thing_uuid, inventory__in=self.get_accessible_inventories()))
```

**The declaration alone refuses nobody**, because the inventory is only known once the view has found what the request is about. `get_inventory()` and `require_role()` ask. `get_accessible_inventories()` returns the inventories the user is a member of, so what it finds may only be shown.

**A view that forgets to ask changes nothing.** Between authentication and the answer, the mixin refuses every SQL command that writes, on all database connections of the thread, until the view has asked for what it declares or for something that never needs less. The request ends with an error 500 that gives no reason, and the log names the view. So a view asks first and writes afterwards. An answer without having asked is the same error, also for reading, because it could show something. Details:

- There is no transaction around the request: SQLite would be locked for everybody else until the answer, and a chat with the AI takes minutes. What a view saved after asking stays, even if it fails later.
- A view that catches the exception doesn't get around it: from then on nothing is saved, and the answer is an error in any case.
- Whoever declares `read` doesn't have to ask, so a view that declares `read` and writes is not stopped. That is meant for the user's own things, like saved filters, and for views that ask according to what they find, like the AI chat or giving back a loan. They have to ask themselves, and need a test for it.
- If something else than a role allows the request, call `note_asked()` and say why, for example for instance administrators.
- Files, the cache and other threads are not covered, and neither is what doesn't go through a view with the mixin. The tools of the AI chat and of MCP ask with `require()` before each call.
- `OPTIONS` needs nothing, it only describes the view.

Outside of views, use `may()`, `require()`, `inventories_for()`, `members_who_may()` and `user_may()` from `roles.py`. `user.inventories` is only for the few places in the list of the test below.

## Tests

- `tests_role_routes.py` goes through all URL patterns. Each view declares an action or is listed with the reason why it needs none. For each route there is an example request, which is sent with every role, once with all switches off and once with all on. A new route without an example fails.
- `tests_role_guard.py` checks that a view that forgets to ask saves nothing. The guard is the same in tests and in production.
- A test refuses new places that go to the members of an inventory past `roles.py`.
- Tests that call `inventory.users.add(user)` make the user Admin. Other roles: `add_member(inventory, user, InventoryRole.VIEWER)`.

For modules from outside, a system check looks for the declaration (`modules.E005`, see `backend/modules/README.md`).

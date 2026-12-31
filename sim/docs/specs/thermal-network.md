# Thermal networks

`sim/thermal.py` solves a steady-state thermal network: the temperatures of a set of nodes joined by links, with heat sources at some nodes and at least one node held at a fixed temperature (the ambient). It is the generic engine of a device's thermal model: the device's repository keeps its geometry, materials and heat sources as data, builds the network from them, and checks the result with `odw sim`.

## Network

```python
net = {
    "nodes":   [{"id": "board"}, {"id": "shell"}, {"id": "ambient", "fixed_c": 25.0}],
    "links":   [{"id": "board-shell", "a": "board", "b": "shell", "kind": "gap",
                 "area_m2": 5.4e-3, "thickness_m": 1.5e-3, "emissivity": [0.9, 0.9]},
                {"id": "shell-out", "a": "shell", "b": "ambient", "kind": "surface",
                 "area_m2": 2.0e-2, "orientation": "vertical", "length_m": 0.095, "emissivity": 0.9}],
    "sources": [{"node": "board", "w": 3.0}],
}
result = thermal.solve(net)   # {"t_c": {...}, "q_w": {...}, "g_w_k": {...}, "iterations": n}
```

| Link kind | Fields (SI) | Conductance |
|---|---|---|
| `conductance` | `g_w_k` | as given |
| `slab` | `k_w_mk`, `area_m2`, `thickness_m` | k·A/L |
| `gap` | `area_m2`, `thickness_m`, `emissivity` [e1, e2] | still-air conduction k·A/d plus radiation between parallel faces, ε = 1/(1/e1 + 1/e2 − 1) |
| `surface` | `area_m2`, `orientation` (`vertical`, `up`, `down`, `none`), `length_m`, `emissivity`, `contact_g_w_k` | natural convection plus radiation to surroundings at the other node's temperature, plus an optional contact conductance |

- **Natural convection:** vertical plates by Churchill and Chu (laminar form); horizontal plates 0.54 Ra^¼ with the hot face up and 0.27 Ra^¼ with it down, the length the area over the perimeter (Incropera et al., *Fundamentals of Heat and Mass Transfer*, §9.6). `none` leaves convection out (a face lying on something).
- **Air:** dry air at 1 atm, properties at the film temperature, linear between 300 K and 350 K (Incropera Table A.4).
- **Radiation:** linearised, h = ε σ (T1² + T2²)(T1 + T2).
- **Solution:** the non-linear links are linearised at the current temperatures and the linear system solved by Gaussian elimination, repeated until no node moves by more than 1 µK (damped after 50 iterations).
- **`power_for(net, node, limit_c, scale_ids=None)`:** the factor on the sources (all, or those at the nodes in `scale_ids`) that brings `node` to `limit_c`, by bisection: the largest load the network holds within a temperature limit.

## Limits of the method

A lumped network gives node averages: a hot spot on a face is above its node's temperature by the spreading the network does not resolve. A model states its nodes' extent, and a check that needs a local temperature adds a spreading term or more nodes. Thin enclosed air layers are taken as still air: for gaps of a few millimetres the Rayleigh number stays below the onset of convection.

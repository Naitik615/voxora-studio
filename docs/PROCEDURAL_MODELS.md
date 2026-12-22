# Assisted procedural jewelry models

This optional route sits beside the RealityKit scan pipeline. It does not reconstruct geometry from photographs.

## User workflow

1. Upload reference photographs, ideally front and side views.
2. Open **Build an assisted template model** on the product card.
3. Either enter parameters manually or choose **Suggest template from photos**. The existing Velona vision configuration supplies a draft for supported simple shapes; it can decline complex products. Every AI dimension is forced to `estimated`, never `measured`, and the draft cannot be generated without user review.
4. Set width, height, thickness, applicable band/stone dimensions and their measured/estimated source. Choose colors and verify the regular stone arrangement. Defaults are examples, not inferred measurements.
5. Acknowledge the layout, then generate. The existing isolated engine node generates a GLB in metres, with simplified PBR materials. Model parameters, dimension provenance and limitations persist in the database and GLB metadata; reference photo IDs persist in the database.
6. Compare the rotating preview with uploaded photos. Explicitly accept the approximation before **Confirm & Save**. The backend enforces this acceptance, including for direct API callers.
7. Reopen the form to edit the saved specification and regenerate. Free-form AI scaling is disabled for procedural models because it would invalidate the saved dimensions.

## Supported templates

- `oval_pendant`: a solid elliptical plate, optionally with identical simplified faceted stones spaced around an ellipse. No inferred settings, prongs, bail, back filigree or engraved details.
- `hoop`: an elliptical annulus with a flat rectangular section. Band thickness is specified on the narrowest ellipse axis; this is not a circular-wire hoop. Stones are not yet supported on this template.

The advisor never executes generated code. All geometry comes from fixed engine templates and bounded schema parameters. Overlapping stones, invalid dimensions and missing review are rejected. Actual colors, gemstone optics and irregular casts are not physically recovered. A clean mesh does not establish fidelity.

## Architecture and files

- `gateway/core/procedural_spec.py`: validated transport contract; no ML/mesh imports.
- `gateway/products/procedural_advisor.py`: photo-assisted draft through the existing Velona client.
- `gateway/products/router.py`: proposal, generation, persisted metadata and confirmation checks.
- `gateway/core/remote_engines.py`: authenticated engine transport; local fallback only in test mode.
- `engines/model_3d/procedural.py`: deterministic mesh generation, material assignment, unit conversion and export validation.
- `engines/server.py`: `/model_3d/procedural` endpoint.
- `web/src/components/ProceduralModelForm.tsx`: editable parameters and provenance.
- `tests/test_procedural.py`: actual GLB exports, topology/dimensions, metadata, invalid input, proposal and approval tests.

No database schema migration is needed for this route. Deploy gateway, engine and frontend together. Existing scan models remain supported. No live deployment, live Velona call or browser/database end-to-end test was performed for this change; proposal responses are mocked in tests. Automatically tracing arbitrary shapes and irregular per-stone annotation are future additions, not current capabilities.

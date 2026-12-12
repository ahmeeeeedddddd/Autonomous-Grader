# Fixed Exam Format (BIO 101 Midterm)

This document defines the standardized A4 exam layout used across all GradeAssist pipeline modules so layout segmentation (Task 2), handwriting recognition (Task 3), MCQ mark detection (Task 4), and evidence overlays (Task 8) share consistent coordinates.

## Page Specifications

- **Paper size**: A4 portrait (`210 mm × 297 mm`), rendered/scanned at **150 DPI** (`1240 × 1754 px`) or **300 DPI** (`2480 × 3508 px`).
- **Margins**: `15 mm` on all sides, with four solid corner fiducial squares (`6 mm × 6 mm`) so Task 2 can deskew and normalize page coordinates reliably.
- **Printable template**: [bio101_midterm_template.html](../data/exam_template/bio101_midterm_template.html) (open in any browser and Print -> Save as PDF at A4, 100% scale, no headers/footers).

## Regions on Page 1 (normalized % of page)

| Region ID | Question | Kind | x (%) | y (%) | w (%) | h (%) | Description |
|---|---|---|---|---|---|---|---|
| `r_name` | `NAME` | `name` | 6.0 | 5.0 | 88.0 | 7.0 | Student Name & Student ID box (masked by Task 2) |
| `r_q1` | `Q1` | `mcq` | 6.0 | 15.0 | 88.0 | 10.0 | MCQ — 4 bubbles (`A`, `B`, `C`, `D`), 2 pts, topic: Organelles |
| `r_q2` | `Q2` | `mcq` | 6.0 | 26.5 | 88.0 | 10.0 | MCQ — 4 bubbles (`A`, `B`, `C`, `D`), 2 pts, topic: Cell membrane |
| `r_q3` | `Q3` | `written` | 6.0 | 39.0 | 88.0 | 19.0 | Short written answer (4 ruled lines), 5 pts, topic: Osmosis |
| `r_q4` | `Q4` | `written` | 6.0 | 60.0 | 88.0 | 16.0 | Short written answer (3 ruled lines), 3 pts, topic: Cell wall |
| `r_q5` | `Q5` | `written` | 6.0 | 78.0 | 88.0 | 17.0 | Short written answer (4 ruled lines), 4 pts, topic: Protein synthesis |

## Questions & Reference Rubric

1. **Q1 (2 pts, Organelles — MCQ)**: Which organelle produces ATP? `(A) Golgi (B) Mitochondria (C) Lysosome (D) Nucleus` — Key: **B**
2. **Q2 (2 pts, Cell membrane — MCQ)**: Which structure regulates what enters and leaves the cell? `(A) Cytoplasm (B) Plasma membrane (C) Ribosome (D) Vacuole` — Key: **B**
3. **Q3 (5 pts, Osmosis — Written)**: Explain how water moves across the cell membrane in a hypertonic solution.
   - `c1` (2 pts): Names the correct process (osmosis)
   - `c2` (2 pts): Direction of water movement (water moves out of the cell)
   - `c3` (1 pt): Consequence for the cell (shrinks / plasmolysis)
4. **Q4 (3 pts, Cell wall — Written)**: What is the function of the cell wall?
   - `c1` (1 pt): Structural support / protection
   - `c2` (2 pts): Prevents cell bursting / lysis
5. **Q5 (4 pts, Protein synthesis — Written)**: Describe the role of ribosomes in protein synthesis.
   - `c1` (2 pts): Reads mRNA template
   - `c2` (2 pts): Links amino acids / coordinates tRNA into a polypeptide chain

# Common task text, version 1 (draft, 2026-11-23)

Owner: W2. The runner sends `common` followed by the submission paragraph of the
row (`submit:no_aci` for rows without OCR-ACI, `submit:aci` for + OCR-ACI rows).
Pair rows therefore share `common` verbatim and differ only in the submission
paragraph (design 9 「제출과 종료 상태」). The OCR-ACI instructions are a separate
file (`config/aci/instructions_v<N>.md`) given to + OCR-ACI rows only.
Placeholders in braces are filled by the runner with the same values for both
rows of a pair. Revise only from train pilots; bump the version for any change.

<!-- common -->
You are working on one photographed document page (photo `{photo_id}`). Its {n_lines} printed English text lines were cropped and rectified into separate line images. They are in the directory `lines/` of your working directory; each file name is the line ID. The attached image is a montage of up to {montage_lines} of these lines, stacked top to bottom (the same picture is saved as `montage.png`).

Goal: preprocess the line images so that a fixed OCR engine reads them as accurately as possible. The OCR engine is EasyOCR (English model, recognition only, the whole line image is read as one text box, colour images are converted to grayscale). After you finish, the runner applies this OCR engine to your submitted preprocessing result for every line and compares the output with hidden reference text by character and word error rate. You never see the reference text.

Rules:
- Apply the same preprocessing to every line of this photo.
- You submit a preprocessing result, not text. Any text you write or type is never used as the OCR prediction.
- A submitted image must be computed from its original line image (filtering, scaling, thresholding and similar operations). Do not draw, render or paste text into an image.
- You have at most {max_turns} steps and {time_limit_min} minutes. If you have not submitted when a limit is reached, every line of this photo is scored as missing (empty prediction). A line missing from your submission is also scored as empty.
- Your session ends as soon as your submission is received. Saying that you are done, or ending without the submission step below, submits nothing.

Available resources: a shell in your working directory with Python 3, OpenCV (`cv2`), NumPy and EasyOCR (`easyocr`, GPU available; `easyocr.Reader(['en'])` loads the same English model the scorer uses).

<!-- submit:no_aci -->
How to submit: for every line image `lines/<line_id>`, write the preprocessed image to `out/<line_id>.png`, keeping the whole original file name and appending `.png` (for example `lines/abc.jpg_rec_l0000.jpg` becomes `out/abc.jpg_rec_l0000.jpg.png`). When all files are written, create an empty file `out/SUBMIT`. Nothing is read before `out/SUBMIT` exists; after that, a line whose PNG is missing or cannot be read is scored as missing.

<!-- submit:aci -->
How to submit: call the `submit` tool. It submits the best preprocessing plan kept so far (see the OCR-ACI instructions), and the runner applies that plan to every original line image.

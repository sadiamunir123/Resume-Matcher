// Dropzone + submit-state handling for the resume upload page
document.addEventListener("DOMContentLoaded", function () {
  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("resume-input");
  const fileChosen = document.getElementById("file-chosen");
  const form = document.getElementById("apply-form");
  const submitBtn = document.getElementById("submit-btn");
  const processing = document.getElementById("processing");

  if (!dropzone) return;

  function showFileName(file) {
    if (!file) return;
    fileChosen.style.display = "block";
    fileChosen.textContent = "✓ " + file.name + " (" + Math.round(file.size / 1024) + " KB)";
  }

  fileInput.addEventListener("change", function () {
    showFileName(fileInput.files[0]);
  });

  ["dragenter", "dragover"].forEach(function (evt) {
    dropzone.addEventListener(evt, function (e) {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach(function (evt) {
    dropzone.addEventListener(evt, function (e) {
      e.preventDefault();
      dropzone.classList.remove("dragover");
    });
  });

  dropzone.addEventListener("drop", function (e) {
    const files = e.dataTransfer.files;
    if (files && files.length) {
      fileInput.files = files;
      showFileName(files[0]);
    }
  });

  form.addEventListener("submit", function () {
    if (!fileInput.files.length) return;
    submitBtn.disabled = true;
    submitBtn.textContent = "Screening in progress…";
    processing.style.display = "flex";
  });
});

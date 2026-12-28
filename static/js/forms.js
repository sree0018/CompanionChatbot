// Show/hide password buttons on the login and sign-up pages.
document.querySelectorAll("[data-toggle-password]").forEach((button) => {
  const input = document.getElementById(button.dataset.togglePassword);
  const use = button.querySelector("use");
  button.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.setAttribute("aria-pressed", String(show));
    button.setAttribute("aria-label", show ? "Hide password" : "Show password");
    use.setAttribute("href", `/static/icons.svg#${show ? "eye-off" : "eye"}`);
  });
});

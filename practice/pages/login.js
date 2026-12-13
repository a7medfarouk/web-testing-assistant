// Same behaviour in both versions: demo / secret123 signs in, anything else shows an error
// and clears the password field.
const form = document.getElementById("login-form");
const user = form.querySelector("input[name=username]");
const password = form.querySelector("input[name=password]");
const error = document.getElementById("error");
form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (user.value === "demo" && password.value === "secret123") {
    window.location.href = "/account";
  } else {
    error.textContent = "Wrong username or password.";
    password.value = "";
  }
});
const headerButton = document.getElementById("header-signin");
if (headerButton) headerButton.addEventListener("click", () => user.focus());

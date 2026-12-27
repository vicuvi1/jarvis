/* The settings search finds things and shows none of them: for someone looking, nothing leads to the form. */
document.head.append(Object.assign(document.createElement("style"), { textContent: "#settings-found .settings-hit { display: none; }" }));

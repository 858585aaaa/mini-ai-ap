(() => {
    const launcher = document.getElementById("md-ai-launcher");
    const chat = document.getElementById("md-ai-chat");
    const closeBtn = document.getElementById("md-ai-close");
    const input = document.getElementById("md-ai-input");
    const sendBtn = document.getElementById("md-ai-send");
    const messages = document.getElementById("md-ai-messages");

    if (!launcher || !chat || !closeBtn ||
        !input || !sendBtn || !messages) {
        console.error("MD AI Robot HTML elements missing");
        return;
    }

    launcher.addEventListener("click", () => {
        chat.classList.toggle("md-ai-hidden");
        if (!chat.classList.contains("md-ai-hidden")) {
            input.focus();
        }
    });

    closeBtn.addEventListener("click", () => {
        chat.classList.add("md-ai-hidden");
    });

    function addMessage(text, type) {
        const div = document.createElement("div");
        div.className = "md-ai-message " + type;
        div.textContent = text;
        messages.appendChild(div);
        messages.scrollTop = messages.scrollHeight;
        return div;
    }

    async function sendRobotMessage() {
        const question = input.value.trim();

        if (!question || sendBtn.disabled) return;

        addMessage(question, "user");
        input.value = "";

        sendBtn.disabled = true;
        const loading = addMessage("MD AI is thinking...", "bot");

        try {
            if (typeof window.mdGetIdToken !== "function") {
                throw new Error("Please sign in again.");
            }

            const token = await window.mdGetIdToken();

            if (!token) {
                throw new Error("Please sign in before chatting.");
            }

            const response = await fetch("/ask", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + token
                },
                body: JSON.stringify({
                    message: question
                })
            });

            const data = await response.json();
            loading.remove();

            if (!response.ok) {
                throw new Error(data.error || "AI request failed.");
            }

            const answer = data.answer;

            if (answer === undefined || answer === null) {
                throw new Error("Invalid response from AI server.");
            }

            addMessage(String(answer), "bot");

        } catch (error) {
            loading.remove();
            addMessage(
                error.message || "Connection problem. Please try again.",
                "bot"
            );
            console.error("MD AI Robot Error:", error);

        } finally {
            sendBtn.disabled = false;
            input.focus();
        }
    }

    sendBtn.addEventListener("click", sendRobotMessage);

    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            sendRobotMessage();
        }
    });

})();
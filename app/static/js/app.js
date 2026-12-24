/* MarginDesk — order ticket behaviour + small niceties. Vanilla JS only. */

(function () {
  "use strict";

  // ------------------------------------------------------------ order ticket
  var ticket = document.getElementById("order-ticket");
  if (ticket) {
    var sideInput = ticket.querySelector("[name=side]");
    var accountSel = ticket.querySelector("[name=account_id]");
    var stockSel = ticket.querySelector("[name=stock_id]");
    var qtyInput = ticket.querySelector("[name=qty]");
    var priceInput = document.getElementById("ticket-price");
    var valueOut = document.getElementById("ticket-value");
    var neededOut = document.getElementById("ticket-needed");
    var marginOut = document.getElementById("ticket-margin");
    var submitBtn = document.getElementById("ticket-submit");
    var buyBtn = document.getElementById("side-buy");
    var sellBtn = document.getElementById("side-sell");

    function availMargin() {
      var opt = accountSel.options[accountSel.selectedIndex];
      return opt ? parseFloat(opt.getAttribute("data-avail") || "0") : 0;
    }

    function refresh() {
      var qty = parseInt(qtyInput.value, 10) || 0;
      var price = parseFloat(priceInput.value) || 0;
      var value = qty * price;
      var avail = availMargin();
      var isBuy = sideInput.value === "BUY";
      var stock = stockSel.options[stockSel.selectedIndex];
      var needed = isBuy ? value * parseFloat(stock.getAttribute("data-rate")) : 0;

      neededOut.textContent = needed.toLocaleString("en-IN", {
        minimumFractionDigits: 2, maximumFractionDigits: 2 });
      valueOut.textContent = value.toLocaleString("en-IN", {
        minimumFractionDigits: 2, maximumFractionDigits: 2 });
      marginOut.textContent = avail.toLocaleString("en-IN", {
        minimumFractionDigits: 2, maximumFractionDigits: 2 });

      var over = needed > avail;
      marginOut.classList.toggle("warn", over);
      submitBtn.disabled = over || qty <= 0 || price <= 0;
    }

    function setSide(side) {
      sideInput.value = side;
      var isBuy = side === "BUY";
      buyBtn.className = isBuy ? "on-buy" : "";
      sellBtn.className = isBuy ? "" : "on-sell";
      submitBtn.className = "btn btn-block " + (isBuy ? "btn-buy" : "btn-sell");
      submitBtn.textContent = isBuy ? "Buy" : "Sell";
      refresh();
    }

    function fetchPrice() {
      var id = stockSel.value;
      if (!id) return;
      fetch("/api/price/" + id)
        .then(function (r) { return r.json(); })
        .then(function (d) {
          if (d && d.price != null) {
            priceInput.value = d.price.toFixed(2);
            refresh();
          }
        })
        .catch(function () { /* price unknown; submit stays disabled */ });
    }

    buyBtn.addEventListener("click", function () { setSide("BUY"); });
    sellBtn.addEventListener("click", function () { setSide("SELL"); });
    stockSel.addEventListener("change", fetchPrice);
    accountSel.addEventListener("change", refresh);
    qtyInput.addEventListener("input", refresh);

    setSide(sideInput.value || "BUY");
    fetchPrice();
  }

  // ------------------------------------------------- watchlist row -> ticket
  document.querySelectorAll("[data-pick-stock]").forEach(function (row) {
    row.addEventListener("click", function () {
      var sel = document.querySelector("#order-ticket [name=stock_id]");
      if (!sel) return;
      sel.value = row.getAttribute("data-pick-stock");
      sel.dispatchEvent(new Event("change"));
      sel.scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  });

  // ------------------------------------- on phones, bring the current tab into view
  var nav = document.querySelector(".mainnav");
  var tab = nav && nav.querySelector(".active");
  if (tab) nav.scrollLeft = tab.offsetLeft - (nav.clientWidth - tab.offsetWidth) / 2;

  // ------------------------------------------------------- confirm dialogues
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!window.confirm(form.getAttribute("data-confirm"))) e.preventDefault();
    });
  });

  document.querySelectorAll(".flash .close").forEach(function (button) {
    button.addEventListener("click", function () { button.closest(".flash").remove(); });
  });

  // --------------------------------------------------- flash auto-dismissal
  window.setTimeout(function () {
    document.querySelectorAll(".flash").forEach(function (el) {
      el.style.transition = "opacity .4s";
      el.style.opacity = "0";
      window.setTimeout(function () { el.remove(); }, 450);
    });
  }, 6000);
})();

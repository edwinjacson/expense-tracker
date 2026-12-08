"use strict";  // turns on stricter JavaScript rules, which catch silly mistakes early

const state = { month: "" };  // the month currently shown, as 'YYYY-MM'

const $ = (selector) => document.querySelector(selector);  // short helper for finding one element by CSS selector

function currentMonth() {  // returns today's month as 'YYYY-MM'
  const now = new Date();  // the current date and time
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;  // months are 0-based in JavaScript, so add 1
}

function todayIso() {  // returns today's date as 'YYYY-MM-DD' for the date input
  return `${currentMonth()}-${String(new Date().getDate()).padStart(2, "0")}`;  // reuse currentMonth and add the day
}

function monthRange(month) {  // turns 'YYYY-MM' into the first and last day of that month
  const [year, monthNumber] = month.split("-").map(Number);  // "2026-12" -> [2026, 12]
  const lastDay = new Date(year, monthNumber, 0).getDate();  // day 0 of the next month is the last day of this one
  return {
    year,  // used by the summary endpoint
    monthNumber,  // used by the summary endpoint
    start: `${month}-01`,  // first day as text
    end: `${month}-${String(lastDay).padStart(2, "0")}`,  // last day as text
  };
}

async function api(path, options = {}) {  // small wrapper around fetch that handles JSON and errors
  const response = await fetch(path, {  // make the HTTP request
    headers: { "Content-Type": "application/json" },  // tell the server we send JSON
    ...options,  // allow the caller to override method or body
  });
  if (response.status === 204) return null;  // 204 means success with no body
  const body = await response.json().catch(() => ({}));  // parse JSON; fall back to an empty object if parsing fails
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);  // turn server errors into exceptions
  return body;  // the parsed JSON response
}

function showError(message) {  // displays an error banner, or hides it when message is empty
  const banner = $("#error");  // the banner element
  banner.textContent = message;  // textContent never interprets HTML, so messages are safe to show
  banner.hidden = !message;  // hidden when there is no message
}

function cell(text, className) {  // builds a table cell with safe text content
  const td = document.createElement("td");  // a new <td> element
  td.textContent = text;  // set the text; no HTML parsing happens
  if (className) td.className = className;  // optional CSS class, such as 'num' for right alignment
  return td;  // return the finished cell
}

function listItem(name, amount) {  // builds one summary row with a name on the left and amount on the right
  const li = document.createElement("li");  // a new <li> element
  const label = document.createElement("span");  // holds the category name
  label.textContent = name;  // safe text
  const value = document.createElement("span");  // holds the amount
  value.textContent = amount;  // safe text
  li.append(label, value);  // add both spans to the row
  return li;  // return the row
}

async function loadCategories() {  // fills both category drop-downs from the server list
  const { categories } = await api("/api/categories");  // ask the server for the allowed names
  const formSelect = $("#category");  // the drop-down in the add form
  const filterSelect = $("#filter-category");  // the drop-down that filters the table
  for (const name of categories) {  // add one option per category
    formSelect.append(new Option(name, name));  // new Option(text, value) builds <option> safely
    filterSelect.append(new Option(name, name));  // same options for the filter
  }
}

function renderExpenses(expenses, total) {  // draws the table rows
  const tbody = $("#expenses tbody");  // the table body
  tbody.replaceChildren();  // remove every existing row before drawing the new ones
  if (expenses.length === 0) {  // nothing to show
    const tr = document.createElement("tr");  // a single row explaining the empty state
    const td = cell("No expenses for this period.");  // the message cell
    td.colSpan = 5;  // stretch across all five columns
    tr.append(td);
    tbody.append(tr);
  }
  for (const expense of expenses) {  // one row per expense
    const tr = document.createElement("tr");  // a new table row
    const actions = document.createElement("td");  // the cell that holds the delete button
    const button = document.createElement("button");  // the delete button
    button.type = "button";  // not a submit button, so it cannot submit a form by accident
    button.className = "danger";  // red styling from style.css
    button.textContent = "Delete";  // button label
    button.addEventListener("click", () => removeExpense(expense.id));  // delete this row's expense when clicked
    actions.append(button);  // put the button in its cell
    tr.append(
      cell(expense.spent_on),  // date column
      cell(expense.category),  // category column
      cell(expense.description),  // description column
      cell(expense.amount, "num"),  // amount column, right-aligned
      actions,  // delete button column
    );
    tbody.append(tr);  // add the finished row to the table
  }
  $("#list-total").textContent = `Total: ${total}`;  // show the total under the table
}

function renderSummary(data) {  // draws the category totals
  const list = $("#summary");  // the list element
  list.replaceChildren();  // clear the old rows
  const entries = Object.entries(data.totals);  // [[name, amount], ...]
  if (entries.length === 0) {  // no spending this month
    const li = document.createElement("li");  // a row that explains the empty state
    li.textContent = "Nothing recorded this month.";  // message
    list.append(li);
  }
  for (const [name, amount] of entries) list.append(listItem(name, amount));  // one row per category
  $("#summary-total").textContent = `Total: ${data.total}`;  // grand total
}

async function loadExpenses() {  // fetches the table rows for the selected month and category
  const { start, end } = monthRange(state.month);  // first and last day of the month
  const params = new URLSearchParams({ start, end });  // build '?start=...&end=...' safely
  const category = $("#filter-category").value;  // the selected filter, or '' for all
  if (category) params.set("category", category);  // only add the filter when one is chosen
  const data = await api(`/api/expenses?${params}`);  // call the list endpoint
  renderExpenses(data.expenses, data.total);  // draw the result
}

async function loadSummary() {  // fetches the category totals for the selected month
  const { year, monthNumber } = monthRange(state.month);  // split the month into year and number
  const data = await api(`/api/summary?year=${year}&month=${monthNumber}`);  // call the summary endpoint
  renderSummary(data);  // draw the result
}

async function refresh() {  // reloads both panels for the current month and filter
  try {
    showError("");  // clear any old error
    await Promise.all([loadExpenses(), loadSummary()]);  // load both at the same time
  } catch (err) {
    showError(err.message);  // show the problem in the banner
  }
}

async function removeExpense(id) {  // deletes one expense after the user confirms
  if (!confirm(`Delete expense #${id}?`)) return;  // do nothing when the user cancels
  try {
    await api(`/api/expenses/${id}`, { method: "DELETE" });  // ask the server to delete it
    await refresh();  // reload so the row disappears
  } catch (err) {
    showError(err.message);  // show the problem in the banner
  }
}

function setupEvents() {  // connects page controls to their behaviour
  $("#add-form").addEventListener("submit", async (event) => {  // runs when the add form is submitted
    event.preventDefault();  // stop the browser doing a full page reload
    const form = event.currentTarget;  // the form element
    const values = Object.fromEntries(new FormData(form));  // {amount, category, description, spent_on}
    try {
      await api("/api/expenses", { method: "POST", body: JSON.stringify(values) });  // send the new expense
      form.reset();  // clear the inputs
      $("#spent-on").value = todayIso();  // keep today's date pre-filled for the next entry
      await refresh();  // show the new row and updated totals
    } catch (err) {
      showError(err.message);  // show the validation message from the server
    }
  });
  $("#month").addEventListener("change", (event) => {  // runs when the month picker changes
    state.month = event.target.value;  // remember the new month
    refresh();  // reload the panels
  });
  $("#filter-category").addEventListener("change", refresh);  // reload when the category filter changes
}

async function init() {  // runs once when the page loads
  $("#month").value = currentMonth();  // show the current month in the picker
  state.month = currentMonth();  // and remember it
  $("#spent-on").value = todayIso();  // pre-fill the date input with today
  setupEvents();  // connect the controls
  try {
    await loadCategories();  // fill the drop-downs
  } catch (err) {
    showError(err.message);  // report a failure to load them
  }
  await refresh();  // load the table and summary
}

init();  // start the app

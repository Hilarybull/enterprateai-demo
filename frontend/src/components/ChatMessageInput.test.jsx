import React from "react";
import {afterEach,expect,it,vi} from "vitest";
import {cleanup,fireEvent,render,screen} from "@testing-library/react";
import ChatMessageInput from "./ChatMessageInput";
afterEach(()=>{cleanup();vi.unstubAllGlobals();});
function mount(mobile=false){
  vi.stubGlobal("matchMedia",()=>({matches:mobile}));
  const submit=vi.fn(e=>e.preventDefault());
  render(<form onSubmit={submit}><ChatMessageInput aria-label="Message" defaultValue="Hello"/><button type="submit">Send</button></form>);
  return {submit,input:screen.getByLabelText("Message")};
}
it("uses Enter to submit and leaves Shift+Enter for a newline on a laptop",()=>{
  const {submit,input}=mount();
  expect(fireEvent.keyDown(input,{key:"Enter",shiftKey:true})).toBe(true);
  expect(submit).not.toHaveBeenCalled();
  fireEvent.keyDown(input,{key:"Enter"});expect(submit).toHaveBeenCalledTimes(1);
});
it("leaves mobile Enter for a newline and sends with the button",()=>{
  const {submit,input}=mount(true);
  expect(fireEvent.keyDown(input,{key:"Enter"})).toBe(true);expect(submit).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button",{name:"Send"}));expect(submit).toHaveBeenCalledTimes(1);
});
it("does not submit while an input method is composing",()=>{
  const {submit,input}=mount();fireEvent.keyDown(input,{key:"Enter",isComposing:true});expect(submit).not.toHaveBeenCalled();
});

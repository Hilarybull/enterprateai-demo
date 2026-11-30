import { forwardRef, useLayoutEffect, useRef } from "react";

const ChatMessageInput = forwardRef(function ChatMessageInput({onChange, onKeyDown, className = "", ...props}, ref) {
  const element = useRef(null);
  useLayoutEffect(()=>{
    if (!element.current) return;
    element.current.style.height="auto";
    element.current.style.height=`${Math.min(element.current.scrollHeight,160)}px`;
  },[props.value]);
  return <textarea {...props} ref={node=>{element.current=node;if(typeof ref==="function")ref(node);else if(ref)ref.current=node;}} rows={1} enterKeyHint="enter" className={`max-h-40 resize-none overflow-y-auto ${className}`}
    onChange={event => {
      event.target.style.height = "auto";
      event.target.style.height = `${Math.min(event.target.scrollHeight,160)}px`;
      onChange?.(event);
    }} onKeyDown={event => {
      onKeyDown?.(event);
      if (event.defaultPrevented || event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return;
      const mobile = typeof window.matchMedia === "function" && window.matchMedia("(hover: none) and (pointer: coarse)").matches;
      if (mobile) return;
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }} />;
});
export default ChatMessageInput;

from dotenv import load_dotenv
load_dotenv()

#Import all the packages
from langchain_groq import ChatGroq
from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import interrupt, Command
from pydantic import BaseModel, Field
from typing import Literal, Annotated
from send_email import send_email

### Define the LLM Object
llm = ChatGroq(model="openai/gpt-oss-20b")

### Global state

class EmailState(BaseModel):
    question: str = ""
    mail_reason: str = ""
    recipient_name: str = ""
    recipient_email: str = ""
    subject: str = ""
    body: str = ""
    feedback: str = ""
    feedback_count: int = 0 # Max count 3
    response: str = ""

### Retriever Node 
class UserDetails(BaseModel):
    mail_reason: str = Field(description="Reason of the email, like why user want to send this email")
    recipient_name: str = Field(description="recipient / reciever name, if available else ''")
    recipient_email: str = Field(description="recipient / reciever email address")

def retriever_node(state:EmailState) -> EmailState:
    llm_for_user_details = llm.with_structured_output(UserDetails)
    userDetails:UserDetails = llm_for_user_details.invoke(f"Retrieve the user details from this query:{state.question}")

    #cast(UserDetails, llm_for_user_details.invoke(f"Retrieve the user details from this query:{state.question}"))

    if not userDetails.mail_reason or not userDetails.recipient_name:
        pass

    state.recipient_name = userDetails.recipient_name
    state.recipient_email = userDetails.recipient_email
    state.mail_reason = userDetails.mail_reason

    return state


### Draft Node
class DraftEmail(BaseModel):
    subject: str = Field(description="Email subject within 10 words")
    body: str = Field(description="Email body including proper details, reason and greetings and others")

def draft_node(state:EmailState) -> EmailState:
    "Draft a email"
    draft_email_llm = llm.with_structured_output(DraftEmail)

    prompt = f"""
        Write a emails with these details:
        To: {state.recipient_email}
        Request:{state.mail_reason}

        Please write a proper mail body and subject. Without extra text. Mail body
        max size will be 200 words.
    """

    if state.feedback:
        prompt = f"""
            Revise this email based on the feedback below.
            Current email:
            Subject: {state.subject}
            Body: {state.body}

            feedback: {state.feedback}
            Please write a proper mail body and sbuject. Without extra text and Mail body max size will be 200 words
        """

    draftEmail:DraftEmail = draft_email_llm.invoke(prompt)
    state.subject = draftEmail.subject
    state.body = draftEmail.body

    return state


### Review Node

def review_node(state:EmailState)->EmailState:
    print("\n")
    print("-"*50)
    print("Subject",state.subject,"\n")
    print("Body",state.body,"\n")
    print("-"*50)

    response = interrupt({
        "message":"You want to approve this or re-write this email"
    })

    if response == "yes":
        state.feedback = ""
    else:
        state.feedback = response
        state.feedback_count = state.feedback_count + 1

    return state


def router(state:EmailState) -> Literal["draft","send","cancel"]:
    if state.feedback or state.feedback.strip() == "":
        return "send" 

    if state.feedback_count > 2:
        return "cancel"

    return "draft"

def cancel_node(state:EmailState) -> EmailState:
    state.response = "Email Not sent, Because you reached the limit of feedback count"
    return state


def send_node(state:EmailState) -> EmailState:
    "Send final email"
    res = send_email(state.recipient_email,state.subject,state.body)
    state.response = res
    return state 


graph = StateGraph(EmailState)
graph.add_node("retriver",retriever_node)
graph.add_node("draft",draft_node)
graph.add_node("send",send_node)
graph.add_node("review",review_node)
graph.add_node("cancel",cancel_node)


graph.add_edge(START,"retriver")
graph.add_edge("retriver","draft")
graph.add_edge("draft","review")
graph.add_conditional_edges("review",router)
graph.add_edge("send",END)
graph.add_edge("cancel",END)

final_graph = graph.compile(checkpointer=InMemorySaver())

while True:
    query = input("User:")
    if query == "quit":
        print("Bye..!")
        break

    config = {"configurable":{"thread_id":"3"}}

    res = final_graph.invoke(
        {"question":query},
        config = config
    )

    while True:
        state = final_graph.get_state(config)

        if not state.next:
            break

        print("\n")
        print("-"*50)
        print("Subject: ",res["subject"])
        print("Body:",res["body"])
        print("-"*50)
        feedback = input("Approve to send the mail or provide the feedback:")
        res = final_graph.invoke(
            Command(resume=feedback),
            config=config
        )

    print("AI: ", res["response"])
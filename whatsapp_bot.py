
from flask import Flask , request
from twilio.twiml.messaging_response import MessagingResponse
from multi_agent import *

app = Flask(__name__)

@app.route('/', methods=['GET'])
def test():
    return 'Tested OK...thank you '

@app.route('/webhook', methods=['POST'])
def wbhook():
    incoming_msg = request.values.get('Body','').lower()
    output = incoming_msg[:2] + incoming_msg[-2:]
    resp = MessagingResponse()
    msg = resp.message()
    msg.body(output)
    return str(resp)

    

if __name__ == '__main__':
    app.run(port=5000)

import { MongoClient } from 'mongodb';

const uri = process.env.MONGODB_URI;
let cachedClient = null;

async function connectToDatabase() {
  if (cachedClient) {
    return cachedClient;
  }

  const client = new MongoClient(uri);
  await client.connect();
  cachedClient = client;
  return client;
}

export default async function handler(req, res) {
  // Only allow POST
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }

  const { email, city } = req.body;

  // Validate input
  if (!email || !city) {
    return res.status(400).json({ error: 'Email and city are required' });
  }

  // Basic email validation
  const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
  if (!emailRegex.test(email)) {
    return res.status(400).json({ error: 'Invalid email format' });
  }

  try {
    const client = await connectToDatabase();
    const db = client.db('weekender');
    const subscriptions = db.collection('subscriptions');

    // Check if already subscribed (same email + city)
    const existing = await subscriptions.findOne({
      email: email.toLowerCase(),
      city: city
    });

    if (existing) {
      return res.status(409).json({
        error: 'Already subscribed',
        message: `You're already subscribed to updates for ${city}!`
      });
    }

    // Insert new subscription
    const subscription = {
      email: email.toLowerCase(),
      city: city,
      createdAt: new Date(),
      status: 'active'
    };

    await subscriptions.insertOne(subscription);

    // Create index for faster duplicate checks (idempotent)
    await subscriptions.createIndex(
      { email: 1, city: 1 },
      { unique: true, background: true }
    );

    return res.status(201).json({
      success: true,
      message: `Successfully subscribed to ${city} updates!`
    });

  } catch (error) {
    console.error('Subscription error:', error);

    // Handle duplicate key error (race condition)
    if (error.code === 11000) {
      return res.status(409).json({
        error: 'Already subscribed',
        message: `You're already subscribed to updates for ${city}!`
      });
    }

    return res.status(500).json({ error: 'Failed to subscribe. Please try again.' });
  }
}
